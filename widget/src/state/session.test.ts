import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "../api/client";
import { SessionManager, watchSessionExpiration } from "./session";

class MemoryStorage {
  private readonly values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

function sessionApi(): ReturnType<typeof createApiClient> {
  let sessionNumber = 0;
  return createApiClient("https://api.example.invalid", async () => {
    sessionNumber += 1;
    const now = Date.now();
    return Response.json({
      session_token: `${"a".repeat(42)}${sessionNumber}`,
      session_id: `00000000-0000-4000-8000-00000000000${sessionNumber}`,
      expires_at: new Date(now + 60_000).toISOString(),
      max_expires_at: new Date(now + 4 * 60 * 60_000).toISOString(),
      expires_in_minutes: 1,
    });
  });
}

afterEach(() => {
  vi.useRealTimers();
});

describe("SessionManager", () => {
  it("restores the same session from session storage", async () => {
    const storage = new MemoryStorage();
    const manager = new SessionManager(storage);
    const token = await manager.getToken(sessionApi());

    const restored = new SessionManager(storage);
    expect(restored.currentToken).toBe(token);
    expect(restored.currentSessionId).toBe(manager.currentSessionId);
  });

  it("extends the idle deadline without passing the maximum age", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T12:00:00Z"));
    const manager = new SessionManager(new MemoryStorage());
    await manager.getToken(sessionApi());
    vi.advanceTimersByTime(30_000);

    manager.markActivity();

    expect(manager.remainingSeconds()).toBe(60);
    vi.advanceTimersByTime(4 * 60 * 60_000 - 60_000);
    manager.markActivity();
    expect(manager.remainingSeconds()).toBe(30);
  });

  it("clears expired saved sessions and exposes their history key", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T12:00:00Z"));
    const storage = new MemoryStorage();
    storage.setItem(
      "zit-widget-session",
      JSON.stringify({
        sessionToken: "a".repeat(43),
        sessionId: "00000000-0000-4000-8000-000000000001",
        idleExpiresAt: Date.now() - 1,
        maxExpiresAt: Date.now() + 60_000,
        idleTimeoutMs: 60_000,
      }),
    );

    const manager = new SessionManager(storage);

    expect(manager.currentToken).toBeNull();
    expect(manager.expiredSessionId).toBe("00000000-0000-4000-8000-000000000001");
  });

  it("falls back to memory when session storage is blocked", async () => {
    const blockedStorage = {
      getItem: () => {
        throw new DOMException("Storage is blocked.", "SecurityError");
      },
      setItem: () => {
        throw new DOMException("Storage is blocked.", "SecurityError");
      },
      removeItem: () => {
        throw new DOMException("Storage is blocked.", "SecurityError");
      },
    };
    const manager = new SessionManager(blockedStorage);

    await expect(manager.getToken(sessionApi())).resolves.toHaveLength(43);
    expect(manager.storageAvailable).toBe(false);
    expect(manager.currentSessionId).not.toBeNull();
  });

  it("counts down and starts a fresh session once the deadline is reached", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-29T12:00:00Z"));
    const manager = new SessionManager(new MemoryStorage());
    const api = sessionApi();
    await manager.getToken(api);
    const firstSessionId = manager.currentSessionId;
    const onExpired = vi.fn(() => {
      manager.clear();
      void manager.getToken(api);
    });
    const onTick = vi.fn();
    const stopWatching = watchSessionExpiration(manager, onTick, onExpired);

    await vi.advanceTimersByTimeAsync(60_000);
    await Promise.resolve();

    expect(onTick).toHaveBeenCalledWith(60);
    expect(onExpired).toHaveBeenCalledOnce();
    expect(manager.currentSessionId).not.toBe(firstSessionId);
    stopWatching();
  });
});
