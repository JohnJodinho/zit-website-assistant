import { useEffect } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import type { ApiClient } from "../api/client";
import type { ApiConfig } from "../api/types";
import { SessionManager, watchSessionExpiration } from "./session";

type Props = {
  apiRef: MutableRefObject<ApiClient | null>;
  abortController: MutableRefObject<AbortController | null>;
  config: ApiConfig | null;
  configLoading: boolean;
  expiredSessionPending: boolean;
  getChallengeToken(signal: AbortSignal): Promise<string | undefined>;
  onExpired(sessionId: string): void;
  onSessionCreated(): void;
  open: boolean;
  resetChallenge(): void;
  sessionManager: SessionManager;
  setExpiredSessionPending: Dispatch<SetStateAction<boolean>>;
  setSessionRemainingSeconds: Dispatch<SetStateAction<number>>;
  setStatusMessage: Dispatch<SetStateAction<string>>;
};

export function useSessionLifecycle({
  apiRef,
  abortController,
  config,
  configLoading,
  expiredSessionPending,
  getChallengeToken,
  onExpired,
  onSessionCreated,
  open,
  resetChallenge,
  sessionManager,
  setExpiredSessionPending,
  setSessionRemainingSeconds,
  setStatusMessage,
}: Props): void {
  useEffect(
    () => watchSessionExpiration(sessionManager, setSessionRemainingSeconds, onExpired),
    [onExpired, sessionManager, setSessionRemainingSeconds],
  );

  useEffect(() => {
    if (
      !expiredSessionPending ||
      !open ||
      configLoading ||
      !config?.enabled ||
      config.maintenance_message
    ) return;
    const currentApi = apiRef.current;
    if (!currentApi) return;
    setExpiredSessionPending(false);
    const controller = new AbortController();
    abortController.current = controller;
    resetChallenge();
    void startReplacementSession(
      currentApi,
      sessionManager,
      controller,
      getChallengeToken,
      onSessionCreated,
      setSessionRemainingSeconds,
      setStatusMessage,
      resetChallenge,
      abortController,
    );
  }, [
    abortController,
    apiRef,
    config,
    configLoading,
    expiredSessionPending,
    getChallengeToken,
    onSessionCreated,
    open,
    resetChallenge,
    sessionManager,
    setExpiredSessionPending,
    setSessionRemainingSeconds,
    setStatusMessage,
  ]);
}

async function startReplacementSession(
  api: ApiClient,
  sessions: SessionManager,
  controller: AbortController,
  getChallengeToken: (signal: AbortSignal) => Promise<string | undefined>,
  onSessionCreated: () => void,
  setSessionRemainingSeconds: Dispatch<SetStateAction<number>>,
  setStatusMessage: Dispatch<SetStateAction<string>>,
  resetChallenge: () => void,
  abortController: MutableRefObject<AbortController | null>,
): Promise<void> {
  try {
    const challengeToken = await getChallengeToken(controller.signal);
    if (controller.signal.aborted) return;
    await sessions.getToken(api, challengeToken);
    onSessionCreated();
    setSessionRemainingSeconds(sessions.remainingSeconds());
  } catch {
    if (!controller.signal.aborted) {
      resetChallenge();
      setStatusMessage(
        "Your session expired. A new session could not be started; please try again.",
      );
    }
  } finally {
    if (abortController.current === controller) abortController.current = null;
  }
}
