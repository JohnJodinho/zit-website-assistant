import { describe, expect, it } from "vitest";
import { createChatMessage } from "./message";

describe("createChatMessage", () => {
  it("creates distinct IDs so restored messages cannot collide", () => {
    const first = createChatMessage("user", "First", "complete");
    const second = createChatMessage("user", "Second", "complete");

    expect(first.id).not.toBe(second.id);
  });
});
