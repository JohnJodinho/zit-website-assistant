import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { isHttpUrl, type ApiConfig } from "./api/types";
import { createApiClient, type ApiClient } from "./api/client";
import { ChatPanel } from "./components/ChatPanel";
import {
  connectParent,
  isLayoutMode,
  parseAllowedOrigins,
  sendParentMessage,
  type LayoutMode,
} from "./state/bridge";
import { clearConversation, saveConversation } from "./state/history";
import { readPrivacyDismissed, writePrivacyDismissed } from "./state/privacy";
import { SessionManager } from "./state/session";
import { getInitialConversation } from "./state/conversation-initial-state";
import { useChatActions } from "./state/useChatActions";
import { useSessionLifecycle } from "./state/useSessionLifecycle";
import type { ChatMessage } from "./state/types";

const privacyFallback =
  "Please don't share private information. Your message is sent to third-party AI services and stored for review for up to 30 days. Our warning may not catch everything.";
const allowedOrigins = parseAllowedOrigins(import.meta.env.VITE_PARENT_ORIGINS ?? "");
const turnstileSiteKey = import.meta.env.VITE_TURNSTILE_SITE_KEY?.trim() ?? "";
const privacyUrl = isHttpUrl(import.meta.env.VITE_PRIVACY_URL ?? "")
  ? import.meta.env.VITE_PRIVACY_URL ?? ""
  : "";
const contactUrl = isHttpUrl(import.meta.env.VITE_CONTACT_URL ?? "")
  ? import.meta.env.VITE_CONTACT_URL ?? ""
  : "";
export default function App() {
  const apiRef = useRef<ApiClient | null>(null);
  const parentOriginRef = useRef("");
  const sessionManager = useMemo(() => new SessionManager(), []);
  const [initialConversation] = useState(() => getInitialConversation(sessionManager));
  const [config, setConfig] = useState<ApiConfig | null>(null);
  const [configLoading, setConfigLoading] = useState(true);
  const [configFailed, setConfigFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<LayoutMode>("desktop");
  const [messages, setMessages] = useState<ChatMessage[]>(initialConversation.messages);
  const [historyAvailable, setHistoryAvailable] = useState(initialConversation.available);
  const [sessionId, setSessionId] = useState<string | null>(() => sessionManager.currentSessionId);
  const [sessionRemainingSeconds, setSessionRemainingSeconds] = useState(
    () => sessionManager.remainingSeconds(),
  );
  const [expiredSessionPending, setExpiredSessionPending] = useState(
    () => sessionManager.expiredSessionId !== null,
  );
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [offline, setOffline] = useState(!navigator.onLine);
  const [statusMessage, setStatusMessage] = useState(initialConversation.statusMessage);
  const [messageHint, setMessageHint] = useState("");
  const [remainingSeconds, setRemainingSeconds] = useState(0);
  const [announcement, setAnnouncement] = useState("");
  const [busy, setBusy] = useState(false);
  const [followLatest, setFollowLatest] = useState(true);
  const [showJump, setShowJump] = useState(false);
  const [privacyDismissed, setPrivacyDismissed] = useState(readPrivacyDismissed);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [turnstileToken, setTurnstileToken] = useState("");
  const [turnstileResetKey, setTurnstileResetKey] = useState(0);
  const turnstileTokenRef = useRef("");
  const turnstileWaiter = useRef<((token: string) => void) | null>(null);
  const abortController = useRef<AbortController | null>(null);
  const messageListRef = useRef<HTMLDivElement>(null);

  const receiveTurnstileToken = useCallback((token: string): void => {
    turnstileTokenRef.current = token;
    setTurnstileToken(token);
    if (token && turnstileWaiter.current) {
      turnstileWaiter.current(token);
      turnstileWaiter.current = null;
    }
  }, []);

  const getChallengeToken = useCallback(async (signal: AbortSignal): Promise<string | undefined> => {
    if (!turnstileSiteKey) return undefined;
    if (turnstileTokenRef.current) return turnstileTokenRef.current;
    return new Promise((resolve) => {
      const finish = (token: string): void => {
        signal.removeEventListener("abort", abort);
        if (turnstileWaiter.current === finish) turnstileWaiter.current = null;
        resolve(token || undefined);
      };
      const abort = (): void => finish("");
      turnstileWaiter.current = finish;
      signal.addEventListener("abort", abort, { once: true });
    });
  }, []);

  const resetChallenge = useCallback((): void => {
    turnstileTokenRef.current = "";
    setTurnstileToken("");
    setTurnstileResetKey((current) => current + 1);
  }, []);

  const handleSessionCreated = useCallback((): void => {
    resetChallenge();
    setSessionId(sessionManager.currentSessionId);
  }, [resetChallenge, sessionManager]);

  const handleExpiredSession = useCallback((expiredSessionId: string | null): void => {
    const historyRemoved = clearConversation(expiredSessionId);
    abortController.current?.abort();
    setMessages([]);
    setDraft("");
    setStreaming(false);
    setBusy(false);
    sessionManager.clear();
    setSessionId(null);
    setSessionRemainingSeconds(0);
    setHistoryAvailable(historyRemoved);
    setExpiredSessionPending(true);
    setStatusMessage(
      historyRemoved
        ? "Your chat session expired and was cleared. A new chat is ready."
        : "Your chat session expired and was cleared, but saved history could not be removed from this browser.",
    );
  }, [sessionManager]);

  useSessionLifecycle({
    abortController,
    apiRef,
    config,
    configLoading,
    expiredSessionPending,
    getChallengeToken,
    onExpired: handleExpiredSession,
    onSessionCreated: handleSessionCreated,
    open,
    resetChallenge,
    sessionManager,
    setExpiredSessionPending,
    setSessionRemainingSeconds,
    setStatusMessage,
  });

  const chatActions = useChatActions({
    apiRef,
    abortController,
    config,
    getChallengeToken,
    messages,
    offline,
    onSessionCreated: handleSessionCreated,
    onSessionExpired: handleExpiredSession,
    parentOrigin: parentOriginRef.current,
    remainingSeconds,
    sessionManager,
    setAnnouncement,
    setBusy,
    setCopiedMessageId,
    setDraft,
    setFollowLatest,
    setMessageHint,
    setMessages,
    setRemainingSeconds,
    setShowJump,
    setStatusMessage,
    setStreaming,
    streaming,
  });

  useEffect(() => {
    const disconnect = connectParent(window, allowedOrigins, (init) => {
      try {
        const client = createApiClient(init.apiUrl);
        apiRef.current = client;
        parentOriginRef.current = init.parentOrigin;
        setMode(init.mode);
        setOpen(true);
        setConfigLoading(true);
        setConfigFailed(false);
        if (import.meta.env.DEV && new URL(init.apiUrl).pathname.includes("/__mock-api/offline")) {
          setOffline(true);
        }
        void client
          .getConfig()
          .then((result) => {
            setConfig(result);
            setConfigLoading(false);
            if (!result.enabled && !result.maintenance_message) {
              sendParentMessage(window, init.parentOrigin, { type: "zit:hide" });
            }
          })
          .catch(() => {
            setConfigLoading(false);
            setConfigFailed(true);
          });
      } catch {
        setConfigLoading(false);
        setConfigFailed(true);
      }
    });

    return disconnect;
  }, []);

  useEffect(() => {
    const onOnline = (): void => setOffline(false);
    const onOffline = (): void => setOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  useEffect(() => {
    if (remainingSeconds <= 0) return;
    const timer = window.setInterval(() => {
      setRemainingSeconds((seconds) => Math.max(0, seconds - 1));
    }, 1_000);
    return () => window.clearInterval(timer);
  }, [remainingSeconds]);

  useEffect(() => {
    if (!sessionId) return;
    const saved =
      sessionManager.storageAvailable &&
      saveConversation(
        sessionId,
        messages,
        undefined,
        sessionManager.currentExpiresAt ?? Date.now(),
      );
    if (historyAvailable !== saved) setHistoryAvailable(saved);
    if (!saved) {
      setStatusMessage(
        sessionManager.storageAvailable
          ? "This browser cannot save your conversation history."
          : "This browser cannot save your chat session between visits.",
      );
    }
  }, [historyAvailable, messages, sessionId, sessionManager]);

  useEffect(() => {
    const handleParentMessage = (event: MessageEvent<unknown>): void => {
      if (event.source !== window.parent || event.origin !== parentOriginRef.current) return;
      if (typeof event.data !== "object" || event.data === null || !("type" in event.data)) return;
      if (event.data.type === "zit:open") setOpen(true);
      if (event.data.type === "zit:host-mode" && "mode" in event.data && isLayoutMode(event.data.mode)) {
        setMode(event.data.mode);
      }
    };
    window.addEventListener("message", handleParentMessage);
    return () => window.removeEventListener("message", handleParentMessage);
  }, []);

  useEffect(() => {
    const handleEscape = (event: KeyboardEvent): void => {
      if (event.key === "Escape" && open) closePanel();
    };
    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [open]);

  useEffect(() => {
    const list = messageListRef.current;
    if (!list || !followLatest) return;
    list.scrollTop = list.scrollHeight;
  }, [messages, streaming, followLatest]);

  function closePanel(): void {
    setOpen(false);
    sendParentMessage(window, parentOriginRef.current, { type: "zit:close" });
    sendParentMessage(window, parentOriginRef.current, { type: "zit:focus-launcher" });
  }

  function handleListScroll(): void {
    const list = messageListRef.current;
    if (!list) return;
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 48;
    setFollowLatest(atBottom);
    setShowJump(!atBottom);
  }

  function startNewChat(): void {
    if (messages.length > 0 && !window.confirm("Start a new chat? Your current conversation will be cleared.")) {
      return;
    }
    const historyRemoved = clearConversation(sessionId);
    abortController.current?.abort();
    setMessages([]);
    setDraft("");
    setStatusMessage(
      historyRemoved ? "" : "Saved history could not be removed from this browser.",
    );
    setMessageHint("");
    setBusy(false);
    sessionManager.clear();
    setSessionId(null);
    setSessionRemainingSeconds(0);
    setHistoryAvailable(historyRemoved);
    setExpiredSessionPending(false);
  }

  function retryConfig(): void {
    const currentApi = apiRef.current;
    if (!currentApi) return;
    setConfigLoading(true);
    setConfigFailed(false);
    void currentApi
      .getConfig()
      .then((result) => {
        setConfig(result);
        if (!result.enabled && !result.maintenance_message) {
          sendParentMessage(window, parentOriginRef.current, { type: "zit:hide" });
        }
      })
      .catch(() => setConfigFailed(true))
      .finally(() => setConfigLoading(false));
  }

  const disabled = offline ||
    remainingSeconds > 0 ||
    Boolean(config?.maintenance_message) ||
    (turnstileSiteKey.length > 0 && !turnstileToken && !sessionManager.currentToken);
  return (
    <main className={`widget-shell ${open ? "widget-open" : ""}`} data-mode={mode}>
      {open && (
        <ChatPanel
          announcement={announcement}
          busy={busy}
          config={config}
          configFailed={configFailed}
          configLoading={configLoading}
          contactUrl={contactUrl}
          copiedMessageId={copiedMessageId}
          disabled={disabled}
          draft={draft}
          messageHint={messageHint}
          messageListRef={messageListRef}
          messages={messages}
          mode={mode}
          offline={offline}
          onClose={closePanel}
          onCopy={(id) => void chatActions.copyAnswer(id)}
          onDraftChange={setDraft}
          onFeedback={(id, rating, comment) =>
            chatActions.submitFeedback(id, rating, comment)
          }
          onJump={() => {
            setFollowLatest(true);
            setShowJump(false);
          }}
          onListScroll={handleListScroll}
          onMinimize={() => {
            setOpen(false);
            sendParentMessage(window, parentOriginRef.current, { type: "zit:minimize" });
          }}
          onNewChat={startNewChat}
          onPrivacyDismiss={() => {
            setPrivacyDismissed(true);
            writePrivacyDismissed();
          }}
          onRetry={(id) => chatActions.retryMessage(id)}
          onRetryConfig={retryConfig}
          onStop={chatActions.stopResponse}
          onSubmit={() => void chatActions.sendQuestion(draft)}
          onSuggest={(question) => void chatActions.sendQuestion(question)}
          onTurnstileToken={receiveTurnstileToken}
          privacyDismissed={privacyDismissed}
          privacyNotice={privacyFallback}
          privacyUrl={privacyUrl}
          remainingSeconds={remainingSeconds}
          sessionRemainingSeconds={sessionRemainingSeconds}
          showJump={showJump}
          statusMessage={statusMessage}
          streaming={streaming}
          turnstileResetKey={turnstileResetKey}
          turnstileSiteKey={turnstileSiteKey}
        />
      )}
    </main>
  );
}
