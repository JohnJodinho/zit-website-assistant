import { isChatMeta, isRecord } from "../api/types";
import type { ChatMessage, ChatRole, ChatStatus } from "./types";

export const MAX_HISTORY_MESSAGES = 10;
export const MAX_HISTORY_CHARACTERS = 6_000;

const historyKeyPrefix = "zit-widget-history:";
const historyIndexKey = "zit-widget-history-index";
const defaultSessionLifetimeMs = 4 * 60 * 60_000;
type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

type HistoryIndexEntry = {
  sessionId: string;
  expiresAt: number;
};

export type HistoryResult = {
  messages: ChatMessage[];
  available: boolean;
};

export function readConversation(
  sessionId: string | null,
  storageOverride?: StorageLike | null,
  now: number = Date.now(),
): HistoryResult {
  const storage = storageOverride === undefined ? getLocalStorage() : storageOverride;
  if (!storage) return { messages: [], available: false };
  if (!cleanupAvailable(storage, now)) return { messages: [], available: false };
  if (!sessionId) return { messages: [], available: true };
  return readStoredConversation(sessionId, storage);
}

function cleanupAvailable(storage: StorageLike, now: number): boolean {
  try {
    cleanupExpiredConversations(storage, now);
    return true;
  } catch (error) {
    if (isStorageException(error)) return false;
    throw error;
  }
}

function readStoredConversation(sessionId: string, storage: StorageLike): HistoryResult {
  let serialized: string | null;
  try {
    serialized = storage.getItem(historyKey(sessionId));
  } catch (error) {
    if (isStorageException(error)) return { messages: [], available: false };
    throw error;
  }
  if (!serialized) return { messages: [], available: true };

  let value: unknown;
  try {
    value = JSON.parse(serialized);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    return invalidConversation(sessionId, storage);
  }

  if (!Array.isArray(value)) return invalidConversation(sessionId, storage);

  return {
    messages: boundMessages(
      value.filter(
        (message): message is ChatMessage =>
          isChatMessage(message) &&
          message.text.length <= MAX_HISTORY_CHARACTERS,
      ),
    ),
    available: true,
  };
}

function invalidConversation(sessionId: string, storage: StorageLike): HistoryResult {
  return { messages: [], available: removeConversation(sessionId, storage) };
}

export function saveConversation(
  sessionId: string | null,
  messages: ChatMessage[],
  storageOverride?: StorageLike | null,
  expiresAt: number = Date.now() + defaultSessionLifetimeMs,
): boolean {
  if (!sessionId) return true;
  const storage = storageOverride === undefined ? getLocalStorage() : storageOverride;
  if (!storage) return false;
  const bounded = boundMessages(
    messages.filter(
      (message) =>
        message.status !== "streaming" &&
        message.text.length <= MAX_HISTORY_CHARACTERS,
    ),
  );

  try {
    if (bounded.length === 0) {
      return removeConversation(sessionId, storage);
    } else {
      updateHistoryIndex({ sessionId, expiresAt }, storage);
      storage.setItem(historyKey(sessionId), JSON.stringify(bounded));
      return true;
    }
  } catch (error) {
    if (isStorageException(error)) return false;
    throw error;
  }
}

export function clearConversation(
  sessionId: string | null,
  storageOverride?: StorageLike | null,
): boolean {
  if (!sessionId) return true;
  const storage = storageOverride === undefined ? getLocalStorage() : storageOverride;
  if (!storage) return false;
  return removeConversation(sessionId, storage);
}

function removeConversation(sessionId: string, storage: StorageLike): boolean {
  try {
    storage.removeItem(historyKey(sessionId));
    return removeHistoryIndexEntry(sessionId, storage);
  } catch (error) {
    if (isStorageException(error)) return false;
    throw error;
  }
}

function cleanupExpiredConversations(storage: StorageLike, now: number): void {
  const activeEntries: HistoryIndexEntry[] = [];
  for (const entry of readHistoryIndex(storage)) {
    if (entry.expiresAt <= now) {
      storage.removeItem(historyKey(entry.sessionId));
    } else {
      activeEntries.push(entry);
    }
  }
  writeHistoryIndex(activeEntries, storage);
}

function removeHistoryIndexEntry(sessionId: string, storage: StorageLike): boolean {
  const entries = readHistoryIndex(storage).filter((entry) => entry.sessionId !== sessionId);
  writeHistoryIndex(entries, storage);
  return true;
}

function updateHistoryIndex(entry: HistoryIndexEntry, storage: StorageLike): boolean {
  const entries = readHistoryIndex(storage).filter(
    (existing) => existing.sessionId !== entry.sessionId,
  );
  entries.push(entry);
  writeHistoryIndex(entries, storage);
  return true;
}

function readHistoryIndex(storage: StorageLike): HistoryIndexEntry[] {
  const serialized = storage.getItem(historyIndexKey);
  if (!serialized) return [];
  let value: unknown;
  try {
    value = JSON.parse(serialized);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    storage.removeItem(historyIndexKey);
    return [];
  }
  if (!Array.isArray(value)) {
    storage.removeItem(historyIndexKey);
    return [];
  }
  return value.filter(isHistoryIndexEntry);
}

function writeHistoryIndex(entries: HistoryIndexEntry[], storage: StorageLike): void {
  if (entries.length === 0) {
    storage.removeItem(historyIndexKey);
    return;
  }
  storage.setItem(historyIndexKey, JSON.stringify(entries));
}

function isHistoryIndexEntry(value: unknown): value is HistoryIndexEntry {
  return (
    typeof value === "object" &&
    value !== null &&
    "sessionId" in value &&
    typeof value.sessionId === "string" &&
    "expiresAt" in value &&
    typeof value.expiresAt === "number" &&
    Number.isFinite(value.expiresAt)
  );
}

function boundMessages(messages: ChatMessage[]): ChatMessage[] {
  const bounded = messages.slice(-MAX_HISTORY_MESSAGES);
  while (bounded.length > 0 && totalCharacters(bounded) > MAX_HISTORY_CHARACTERS) {
    bounded.shift();
  }
  return bounded;
}

function totalCharacters(messages: ChatMessage[]): number {
  return messages.reduce((total, message) => total + message.text.length, 0);
}

function isChatMessage(value: unknown): value is ChatMessage {
  if (!isRecord(value)) return false;
  return (
    hasValidMessageIdentity(value) &&
    hasValidMessageContent(value) &&
    hasValidMessageMetadata(value)
  );
}

function hasValidMessageIdentity(value: Record<string, unknown>): boolean {
  return (
    typeof value.id === "string" &&
    isChatRole(value.role) &&
    isChatStatus(value.status)
  );
}

function hasValidMessageContent(value: Record<string, unknown>): boolean {
  return (
    typeof value.text === "string" &&
    (typeof value.traceId === "string" || value.traceId === null)
  );
}

function hasValidMessageMetadata(value: Record<string, unknown>): boolean {
  const validRating =
    value.rating === null ||
    value.rating === -1 ||
    value.rating === 0 ||
    value.rating === 1;
  const validMeta = value.meta === null || isChatMeta(value.meta);
  return typeof value.degraded === "boolean" && validMeta && validRating;
}

function isChatRole(value: unknown): value is ChatRole {
  return value === "user" || value === "assistant";
}

function isChatStatus(value: unknown): value is ChatStatus {
  return (
    value === "streaming" ||
    value === "complete" ||
    value === "incomplete" ||
    value === "stopped" ||
    value === "error"
  );
}

function getLocalStorage(): StorageLike | null {
  try {
    return window.localStorage;
  } catch (error) {
    if (isStorageException(error)) return null;
    throw error;
  }
}

function historyKey(sessionId: string): string {
  return `${historyKeyPrefix}${sessionId}`;
}

function isStorageException(error: unknown): error is DOMException {
  return typeof DOMException !== "undefined" && error instanceof DOMException;
}
