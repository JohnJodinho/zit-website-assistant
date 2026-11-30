import { useRef } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import type { ApiClient } from "../api/client";
import { ApiError, type ApiConfig } from "../api/types";
import { sendParentMessage } from "./bridge";
import { streamWithSession } from "./chat";
import { shouldSubmitRating } from "./feedback";
import {
  canSendQuestion,
  recordStreamEvent,
  updateMessage,
  type StreamProgress,
} from "./message-stream";
import { createChatMessage } from "./message";
import { SessionManager } from "./session";
import type { ChatMessage } from "./types";

type Props = {
  apiRef: MutableRefObject<ApiClient | null>;
  abortController: MutableRefObject<AbortController | null>;
  config: ApiConfig | null;
  getChallengeToken(signal: AbortSignal): Promise<string | undefined>;
  messages: ChatMessage[];
  offline: boolean;
  onSessionCreated(): void;
  onSessionExpired(sessionId: string | null): void;
  parentOrigin: string;
  remainingSeconds: number;
  sessionManager: SessionManager;
  setAnnouncement: Dispatch<SetStateAction<string>>;
  setBusy: Dispatch<SetStateAction<boolean>>;
  setCopiedMessageId: Dispatch<SetStateAction<string | null>>;
  setDraft: Dispatch<SetStateAction<string>>;
  setFollowLatest: Dispatch<SetStateAction<boolean>>;
  setMessageHint: Dispatch<SetStateAction<string>>;
  setMessages: Dispatch<SetStateAction<ChatMessage[]>>;
  setRemainingSeconds: Dispatch<SetStateAction<number>>;
  setShowJump: Dispatch<SetStateAction<boolean>>;
  setStatusMessage: Dispatch<SetStateAction<string>>;
  setStreaming: Dispatch<SetStateAction<boolean>>;
  streaming: boolean;
};

export function useChatActions(props: Props) {
  const reportedTraceIds = useRef(new Set<string>());

  async function sendQuestion(question: string): Promise<void> {
    const cleaned = question.trim();
    const currentApi = props.apiRef.current;
    if (
      !canSendQuestion(
        cleaned,
        currentApi,
        props.streaming,
        props.offline,
        props.remainingSeconds,
        props.config,
      )
    ) return;

    const userMessage = createChatMessage("user", cleaned, "complete");
    const assistantMessage = createChatMessage("assistant", "", "streaming");
    props.setMessages((items) => [...items, userMessage, assistantMessage]);
    props.setDraft("");
    props.setMessageHint("");
    props.setStatusMessage("");
    props.setAnnouncement("");
    props.setStreaming(true);
    props.setFollowLatest(true);
    const controller = new AbortController();
    props.abortController.current = controller;
    const streamData: StreamProgress = {
      answer: "",
      meta: null,
      degraded: false,
    };

    try {
      const result = await streamWithSession(
        currentApi,
        props.sessionManager,
        cleaned,
        controller.signal,
        (event) => recordStreamEvent(event, streamData, assistantMessage, props.setMessages),
        {
          getChallengeToken: props.getChallengeToken,
          onSessionCreated: props.onSessionCreated,
        },
      );
      await applyStreamResult(result, controller.signal, assistantMessage, streamData, currentApi);
    } catch (error) {
      if (controller.signal.aborted) {
        updateMessage(props.setMessages, assistantMessage.id, (message) => ({
          ...message,
          status: "stopped",
        }));
      } else {
        handleRequestFailure(error, assistantMessage, currentApi, cleaned);
      }
    } finally {
      props.setStreaming(false);
      if (props.abortController.current === controller) props.abortController.current = null;
      props.setShowJump(false);
    }
  }

  function handleRequestFailure(
    error: unknown,
    assistantMessage: ChatMessage,
    currentApi: ApiClient,
    question: string,
  ): void {
    props.setMessages((items) =>
      items.filter((message) => message.id !== assistantMessage.id),
    );
    if (error instanceof ApiError && handleKnownApiError(error, question)) return;
    const traceId = error instanceof ApiError ? error.traceId : null;
    props.setMessages((items) => [
      ...items,
      { ...assistantMessage, status: "error", traceId },
    ]);
    props.setBusy(false);
    void reportResponseError(currentApi, traceId);
  }

  function handleKnownApiError(error: ApiError, question: string): boolean {
    if (error.code === "invalid_or_expired_session") {
      props.onSessionExpired(props.sessionManager.currentSessionId);
      return true;
    }
    if (error.status === 429) {
      props.setDraft(question);
      props.setStatusMessage("Please wait a moment before sending another message.");
      props.setRemainingSeconds(30);
      return true;
    }
    if (error.status === 409) {
      props.setDraft(question);
      props.setStatusMessage("Another reply is still in progress. Please wait a moment.");
      props.setRemainingSeconds(3);
      return true;
    }
    if (isMessageTooLong(error)) {
      props.setDraft(question);
      props.setMessageHint("Your message is too long. Please shorten it and try again.");
      return true;
    }
    if (error.status === 422) {
      props.setDraft(question);
      props.setMessageHint("Please check your message and try again.");
      return true;
    }
    if (isAssistantUnavailable(error.code)) {
      sendParentMessage(window, props.parentOrigin, { type: "zit:hide" });
      props.setStatusMessage(
        props.config?.maintenance_message || "The assistant is unavailable right now.",
      );
      return true;
    }
    return false;
  }

  async function reportResponseError(
    currentApi: ApiClient,
    traceId: string | null,
  ): Promise<void> {
    const token = props.sessionManager.currentToken;
    if (!traceId || !token || reportedTraceIds.current.has(traceId)) return;
    reportedTraceIds.current.add(traceId);
    try {
      await currentApi.sendClientEvent(traceId, token, "response_error");
    } catch {
      props.setStatusMessage("We couldn’t record the problem. You can still try your question again.");
    }
  }

  async function applyStreamResult(
    result: Awaited<ReturnType<typeof streamWithSession>>,
    signal: AbortSignal,
    assistantMessage: ChatMessage,
    progress: StreamProgress,
    currentApi: ApiClient,
  ): Promise<void> {
    if (signal.aborted || result.stopped) {
      updateMessage(props.setMessages, assistantMessage.id, (message) => ({
        ...message,
        status: "stopped",
      }));
      return;
    }
    if (result.errorCode || !result.completed) {
      updateMessage(props.setMessages, assistantMessage.id, (message) => ({
        ...message,
        status: "incomplete",
        traceId: progress.meta?.request_id ?? null,
      }));
      await reportResponseError(currentApi, progress.meta?.request_id ?? null);
      return;
    }
    updateMessage(props.setMessages, assistantMessage.id, (message) => ({
      ...message,
      status: "complete",
      traceId: progress.meta?.request_id ?? null,
      meta: progress.meta,
      degraded: progress.degraded,
    }));
    props.setBusy(progress.degraded);
    props.setAnnouncement(`Assistant response: ${progress.answer}`);
  }

  async function submitFeedback(
    messageId: string,
    rating: -1 | 1,
    comment: string,
  ): Promise<boolean> {
    const message = props.messages.find((item) => item.id === messageId);
    const currentApi = props.apiRef.current;
    const token = props.sessionManager.currentToken;
    if (!message?.traceId || !currentApi || !token) return false;
    const normalizedComment = comment.trim();
    if (!shouldSubmitRating(message.rating, rating) && !normalizedComment) return true;
    try {
      await currentApi.sendFeedback(message.traceId, token, rating, normalizedComment);
      props.setMessages((items) =>
        items.map((item) => (item.id === messageId ? { ...item, rating } : item)),
      );
      await currentApi.sendClientEvent(message.traceId, token, "feedback_submitted");
      props.setStatusMessage("");
      return true;
    } catch {
      props.setStatusMessage("Feedback could not be recorded. Please try again later.");
      return false;
    }
  }

  async function copyAnswer(messageId: string): Promise<void> {
    const message = props.messages.find((item) => item.id === messageId);
    if (!message) return;
    try {
      await navigator.clipboard.writeText(message.text);
      props.setCopiedMessageId(messageId);
      window.setTimeout(() => props.setCopiedMessageId(null), 1_500);
    } catch {
      props.setStatusMessage("Copy is unavailable in this browser. You can select the answer text.");
    }
  }

  function retryMessage(messageId: string): void {
    const index = props.messages.findIndex((message) => message.id === messageId);
    const previousUser = props.messages
      .slice(0, index)
      .reverse()
      .find((message) => message.role === "user");
    if (previousUser) void sendQuestion(previousUser.text);
  }

  function stopResponse(): void {
    props.abortController.current?.abort();
  }

  return { copyAnswer, retryMessage, sendQuestion, stopResponse, submitFeedback };
}

function isMessageTooLong(error: ApiError): boolean {
  return error.status === 413 || error.code === "message_too_long";
}

function isAssistantUnavailable(code: string): boolean {
  return code === "assistant_not_available" || code === "assistant_not_in_rollout";
}
