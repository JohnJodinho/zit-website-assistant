import { describe, expect, it } from "vitest";
import { clearConversation, readConversation, saveConversation } from "./history";
import type { ChatMessage } from "./types";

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

function message(id: number, text: string): ChatMessage {
  return {
    id: `message-${id}`,
    role: id % 2 === 0 ? "assistant" : "user",
    text,
    status: "complete",
    traceId: null,
    meta: null,
    degraded: false,
    rating: null,
  };
}

describe("session conversation history", () => {
  it("restores history using the session ID key", () => {
    const storage = new MemoryStorage();
    const messages = [message(1, "Question"), message(2, "Answer")];

    expect(saveConversation("session-1", messages, storage)).toBe(true);
    expect(readConversation("session-1", storage).messages).toEqual(messages);
    expect(readConversation("session-2", storage).messages).toEqual([]);
  });

  it("keeps the newest ten bubbles and stays within the character budget", () => {
    const storage = new MemoryStorage();
    const messages = Array.from({ length: 12 }, (_, index) =>
      message(index, "x".repeat(2_000)),
    );

    expect(saveConversation("session-1", messages, storage)).toBe(true);
    const saved = readConversation("session-1", storage).messages;
    expect(saved).toHaveLength(3);
    expect(saved.at(0)?.id).toBe("message-9");
    expect(saved.reduce((length, item) => length + item.text.length, 0)).toBe(6_000);
  });

  it("does not persist one bubble larger than the total budget", () => {
    const storage = new MemoryStorage();

    expect(saveConversation("session-1", [message(1, "x".repeat(6_001))], storage)).toBe(true);
    expect(readConversation("session-1", storage).messages).toEqual([]);
  });

  it("does not let an oversized bubble evict earlier saved messages", () => {
    const storage = new MemoryStorage();
    saveConversation("session-1", [message(1, "Earlier question")], storage);

    expect(
      saveConversation(
        "session-1",
        [message(1, "Earlier question"), message(2, "x".repeat(6_001))],
        storage,
      ),
    ).toBe(true);
    expect(readConversation("session-1", storage).messages).toEqual([
      message(1, "Earlier question"),
    ]);
  });

  it("wipes the history for a new chat", () => {
    const storage = new MemoryStorage();
    saveConversation("session-1", [message(1, "Question")], storage);

    expect(clearConversation("session-1", storage)).toBe(true);
    expect(readConversation("session-1", storage).messages).toEqual([]);
  });

  it("wipes the history when a session expires", () => {
    const storage = new MemoryStorage();
    saveConversation("session-1", [message(1, "Question")], storage);

    expect(clearConversation("session-1", storage)).toBe(true);
    expect(readConversation("session-1", storage).messages).toEqual([]);
  });

  it("removes expired history on the next widget start", () => {
    const storage = new MemoryStorage();
    saveConversation("session-1", [message(1, "Question")], storage, 1_000);

    expect(readConversation(null, storage, 1_001)).toEqual({
      messages: [],
      available: true,
    });
    expect(storage.getItem("zit-widget-history:session-1")).toBeNull();
  });

  it("falls back to memory when browser storage is blocked", () => {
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

    expect(readConversation("session-1", blockedStorage)).toEqual({
      messages: [],
      available: false,
    });
    expect(saveConversation("session-1", [message(1, "Question")], blockedStorage)).toBe(false);
    expect(clearConversation("session-1", blockedStorage)).toBe(false);
  });
});
