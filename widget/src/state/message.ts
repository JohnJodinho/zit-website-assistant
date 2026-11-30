import type { ChatMessage } from "./types";

export function createChatMessage(
  role: ChatMessage["role"],
  text: string,
  status: ChatMessage["status"],
): ChatMessage {
  return {
    id: `message-${crypto.randomUUID()}`,
    role,
    text,
    status,
    traceId: null,
    meta: null,
    degraded: false,
    rating: null,
  };
}
