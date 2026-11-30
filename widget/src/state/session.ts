import type { ApiClient, SessionInfo } from "../api/client";
import { isRecord } from "../api/types";

type SessionStorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const sessionStorageKey = "zit-widget-session";

export class SessionManager {
  private session: SessionInfo | null = null;
  private available = true;
  expiredSessionId: string | null = null;

  constructor(
    private readonly storage: SessionStorageLike | null = getSessionStorage(),
    private readonly now: () => number = Date.now,
  ) {
    const restored = restoreSession(storage, now());
    this.session = restored.session;
    this.expiredSessionId = restored.expiredSessionId;
    this.available = restored.available;
  }

  get currentToken(): string | null {
    return this.session?.sessionToken ?? null;
  }

  get currentSessionId(): string | null {
    return this.session?.sessionId ?? null;
  }

  get currentExpiresAt(): number | null {
    if (!this.session) return null;
    return Math.min(this.session.idleExpiresAt, this.session.maxExpiresAt);
  }

  get storageAvailable(): boolean {
    return this.available;
  }

  remainingSeconds(): number {
    const expiresAt = this.currentExpiresAt;
    return expiresAt === null ? 0 : Math.max(0, Math.ceil((expiresAt - this.now()) / 1_000));
  }

  async getToken(api: ApiClient, turnstileToken?: string): Promise<string> {
    if (this.session) return this.session.sessionToken;
    this.session = await api.createSession(turnstileToken);
    this.saveSession();
    return this.session.sessionToken;
  }

  markActivity(): void {
    if (!this.session) return;
    this.session = {
      ...this.session,
      idleExpiresAt: Math.min(
        this.now() + this.session.idleTimeoutMs,
        this.session.maxExpiresAt,
      ),
    };
    this.saveSession();
  }

  clear(): void {
    this.session = null;
    this.removeSavedSession();
  }

  private saveSession(): void {
    if (!this.storage || !this.session) return;
    try {
      this.storage.setItem(sessionStorageKey, JSON.stringify(this.session));
    } catch (error) {
      if (!isStorageException(error)) throw error;
      this.available = false;
    }
  }

  private removeSavedSession(): void {
    if (!this.storage) return;
    try {
      this.storage.removeItem(sessionStorageKey);
    } catch (error) {
      if (!isStorageException(error)) throw error;
      this.available = false;
    }
  }
}

export function watchSessionExpiration(
  sessions: SessionManager,
  onTick: (remainingSeconds: number) => void,
  onExpired: (sessionId: string) => void,
): () => void {
  let notifiedSessionId: string | null = null;
  const tick = (): void => {
    const sessionId = sessions.currentSessionId;
    const remaining = sessions.remainingSeconds();
    onTick(remaining);
    if (!sessionId || remaining > 0 || sessionId === notifiedSessionId) return;
    notifiedSessionId = sessionId;
    onExpired(sessionId);
  };
  tick();
  const timer = window.setInterval(tick, 1_000);
  return () => window.clearInterval(timer);
}

function getSessionStorage(): SessionStorageLike | null {
  try {
    return window.sessionStorage;
  } catch (error) {
    if (isStorageException(error)) return null;
    throw error;
  }
}

function restoreSession(
  storage: SessionStorageLike | null,
  now: number,
): {
  session: SessionInfo | null;
  expiredSessionId: string | null;
  available: boolean;
} {
  if (!storage) return { session: null, expiredSessionId: null, available: false };
  try {
    const serialized = storage.getItem(sessionStorageKey);
    if (!serialized) return { session: null, expiredSessionId: null, available: true };
    const session = parseStoredSession(serialized, storage);
    if (!session) return { session: null, expiredSessionId: null, available: true };
    if (Math.min(session.idleExpiresAt, session.maxExpiresAt) <= now) {
      storage.removeItem(sessionStorageKey);
      return { session: null, expiredSessionId: session.sessionId, available: true };
    }
    return { session, expiredSessionId: null, available: true };
  } catch (error) {
    if (!isStorageException(error)) throw error;
    return { session: null, expiredSessionId: null, available: false };
  }
}

function parseStoredSession(serialized: string, storage: SessionStorageLike): SessionInfo | null {
  let value: unknown;
  try {
    value = JSON.parse(serialized);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    storage.removeItem(sessionStorageKey);
    return null;
  }
  if (isStoredSession(value)) return value;
  storage.removeItem(sessionStorageKey);
  return null;
}

function isStoredSession(value: unknown): value is SessionInfo {
  return (
    isRecord(value) &&
    isSessionToken(value.sessionToken) &&
    isSessionId(value.sessionId) &&
    isFiniteNumber(value.idleExpiresAt) &&
    isFiniteNumber(value.maxExpiresAt) &&
    isPositiveNumber(value.idleTimeoutMs)
  );
}

function isSessionToken(value: unknown): value is string {
  return typeof value === "string" && value.length >= 40;
}

function isSessionId(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value)
  );
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isPositiveNumber(value: unknown): value is number {
  return isFiniteNumber(value) && value > 0;
}

function isStorageException(error: unknown): error is DOMException {
  return typeof DOMException !== "undefined" && error instanceof DOMException;
}
