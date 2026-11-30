import { Send, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, KeyboardEvent } from "react";
import type { ReactNode } from "react";
import { getSensitiveRanges, limitMessageLength, MESSAGE_MAX_CHARACTERS } from "../state/pii";
import { setComposerHeight } from "../utils/cssVariables";

type Props = {
  value: string;
  disabled: boolean;
  mobile: boolean;
  streaming: boolean;
  remainingSeconds: number;
  messageHint: string;
  privacyNotice: string;
  onChange(value: string): void;
  onSubmit(): void;
  onStop(): void;
};

export function Composer({
  value,
  disabled,
  mobile,
  streaming,
  remainingSeconds,
  messageHint,
  privacyNotice,
  onChange,
  onSubmit,
  onStop,
}: Props) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const [piiConfirmed, setPiiConfirmed] = useState(false);
  const sensitiveRanges = getSensitiveRanges(value);
  const hasSensitiveData = sensitiveRanges.length > 0;

  useEffect(() => {
    if (textareaRef.current) setComposerHeight(textareaRef.current);
  }, [textareaRef, value]);

  useEffect(() => {
    setPiiConfirmed(false);
  }, [value]);

  return (
    <div className="composer" role="group" aria-label="Message composer">
      <label className="sr-only" htmlFor="chat-message">Write a message</label>
      <div className="composer-editor">
        <textarea
          autoComplete="off"
          id="chat-message"
          aria-describedby={hasSensitiveData ? "pii-warning" : undefined}
          maxLength={MESSAGE_MAX_CHARACTERS}
          onChange={(event) => {
            setPiiConfirmed(false);
            handleComposerChange(event, onChange);
          }}
          onKeyDown={(event) =>
            handleComposerKeyDown(event, onSubmit, mobile, hasSensitiveData, piiConfirmed)
          }
          onScroll={(event) => {
            if (overlayRef.current) overlayRef.current.scrollTop = event.currentTarget.scrollTop;
          }}
          placeholder="Write a message..."
          ref={textareaRef}
          rows={1}
          value={value}
        />
        <div aria-hidden="true" className="composer-overlay" ref={overlayRef}>
          {renderSensitiveText(value, sensitiveRanges)}
        </div>
      </div>
      {value.length >= 400 && <CharacterCount length={value.length} />}
      <ComposerButton
        disabled={disabled || (hasSensitiveData && !piiConfirmed)}
        onSubmit={onSubmit}
        onStop={onStop}
        remainingSeconds={remainingSeconds}
        streaming={streaming}
        value={value}
      />
      <p className="composer-note">
        AI can make mistakes. Confirm fees and dates with admissions.
      </p>
      <p className="privacy-reminder">{privacyNotice}</p>
      {hasSensitiveData && (
        <div className="pii-warning" id="pii-warning" role="alert">
          <p>
            Possible personal information detected. Remove it if you can; this
            check may miss other sensitive details.
          </p>
          <label>
            <input
              checked={piiConfirmed}
              onChange={(event) => setPiiConfirmed(event.currentTarget.checked)}
              type="checkbox"
            />
            I understand and want to send this message.
          </label>
        </div>
      )}
      {messageHint && <p className="composer-hint" role="status">{messageHint}</p>}
    </div>
  );
}

function handleComposerKeyDown(
  event: KeyboardEvent<HTMLTextAreaElement>,
  onSubmit: () => void,
  mobile: boolean,
  hasSensitiveData: boolean,
  piiConfirmed: boolean,
): void {
  if (event.key === "Enter" && !event.shiftKey && !mobile) {
    event.preventDefault();
    if (!hasSensitiveData || piiConfirmed) onSubmit();
  }
}

function handleComposerChange(
  event: ChangeEvent<HTMLTextAreaElement>,
  onChange: (value: string) => void,
): void {
  const value = limitMessageLength(event.currentTarget.value);
  event.currentTarget.value = value;
  onChange(value);
  setComposerHeight(event.currentTarget);
}

function renderSensitiveText(
  text: string,
  ranges: ReturnType<typeof getSensitiveRanges>,
): ReactNode {
  const parts: ReactNode[] = [];
  let cursor = 0;
  ranges.forEach((range, index) => {
    if (range.start > cursor) {
      parts.push(<span key={`plain-${index}`}>{text.slice(cursor, range.start)}</span>);
    }
    parts.push(
      <mark className="pii-highlight" key={`sensitive-${index}`}>
        {text.slice(range.start, range.end)}
      </mark>,
    );
    cursor = range.end;
  });
  if (cursor < text.length) parts.push(<span key="plain-end">{text.slice(cursor)}</span>);
  return parts.length > 0 ? parts : "\u00a0";
}

function CharacterCount({ length }: { length: number }) {
  return (
    <span className="character-count" aria-live="polite">
      {length} / {MESSAGE_MAX_CHARACTERS}
    </span>
  );
}

function ComposerButton({
  disabled,
  onSubmit,
  onStop,
  remainingSeconds,
  streaming,
  value,
}: {
  disabled: boolean;
  onSubmit(): void;
  onStop(): void;
  remainingSeconds: number;
  streaming: boolean;
  value: string;
}) {
  return (
    <button
      aria-label={streaming ? "Stop response" : "Send message"}
      className="send-button"
      disabled={streaming ? false : disabled || value.trim().length === 0}
      onClick={streaming ? onStop : onSubmit}
      type="button"
    >
      {streaming ? (
        <Square aria-hidden="true" size={17} />
      ) : remainingSeconds > 0 ? (
        `Wait ${remainingSeconds}s`
      ) : (
        <Send aria-hidden="true" size={18} />
      )}
    </button>
  );
}
