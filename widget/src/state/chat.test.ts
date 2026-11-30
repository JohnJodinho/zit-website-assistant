import { describe, expect, it, vi } from "vitest";
import { createApiClient } from "../api/client";
import type { SseEvent } from "../api/types";
import { streamWithSession } from "./chat";
import { SessionManager } from "./session";

const sessionToken = "mock_session_token_123456789012345678901234";

function sessionResponse(token: string): Response {
  const now = Date.now();
  return Response.json({
    session_token: token,
    session_id: "00000000-0000-4000-8000-000000000001",
    expires_at: new Date(now + 30 * 60_000).toISOString(),
    max_expires_at: new Date(now + 4 * 60 * 60_000).toISOString(),
    expires_in_minutes: 30,
  });
}

describe("streamWithSession", () => {
  it("does not silently create a new session or replay a message after expiry", async () => {
    let sessionCalls = 0;
    let chatCalls = 0;
    const fetcher: typeof fetch = async (input) => {
      const url = input.toString();
      if (url.endsWith("/api/v1/sessions")) {
        sessionCalls += 1;
        return sessionResponse(sessionToken);
      }
      chatCalls += 1;
      return Response.json(
        { error: { code: "invalid_or_expired_session" } },
        { status: 401 },
      );
    };
    const api = createApiClient("https://api.example.invalid", fetcher);
    const events: SseEvent[] = [];
    const sessions = new SessionManager();
    await expect(
      streamWithSession(
        api,
        sessions,
        "How do I apply?",
        new AbortController().signal,
        (event) => events.push(event),
      ),
    ).rejects.toMatchObject({ status: 401, code: "invalid_or_expired_session" });

    expect(sessionCalls).toBe(1);
    expect(chatCalls).toBe(1);
    expect(events).toEqual([]);
    sessions.clear();
  });

  it("keeps a failed network request explicit", async () => {
    const fetcher: typeof fetch = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const api = createApiClient("https://api.example.invalid", fetcher);

    await expect(api.getConfig()).rejects.toThrow("Failed to fetch");
  });
});
