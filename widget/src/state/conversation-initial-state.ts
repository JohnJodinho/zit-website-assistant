import { clearConversation, readConversation } from "./history";
import type { SessionManager } from "./session";

export function getInitialConversation(sessionManager: SessionManager) {
  const expiredSessionId = sessionManager.expiredSessionId;
  const removedExpiredHistory = expiredSessionId
    ? clearConversation(expiredSessionId)
    : true;
  const conversation = readConversation(sessionManager.currentSessionId);
  const available = conversation.available && removedExpiredHistory;
  let statusMessage = "";

  if (expiredSessionId) {
    statusMessage = available
      ? "Your previous chat session expired and was cleared."
      : "Your previous chat session expired, but its saved history could not be removed.";
  } else if (!sessionManager.storageAvailable) {
    statusMessage = "This browser cannot save your chat session between visits.";
  } else if (!conversation.available) {
    statusMessage = "This browser cannot save your conversation history.";
  }

  return { ...conversation, available, statusMessage };
}
