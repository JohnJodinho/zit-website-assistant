import { flushSync } from "react-dom";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Composer } from "./Composer";

describe("Composer", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    flushSync(() => root.unmount());
    container.remove();
  });

  it("sends from a button without triggering native form submission", () => {
    const onSubmit = vi.fn();
    const nativeSubmit = vi.fn();
    container.addEventListener("submit", nativeSubmit);
    renderComposer(onSubmit);

    const sendButton = container.querySelector<HTMLButtonElement>(".send-button");
    if (!sendButton) throw new Error("The composer send button was not rendered.");
    sendButton.click();

    expect(onSubmit).toHaveBeenCalledOnce();
    expect(nativeSubmit).not.toHaveBeenCalled();
    expect(container.querySelector("form")).toBeNull();
  });

  it("sends on Enter on desktop without submitting a form", () => {
    const onSubmit = vi.fn();
    const nativeSubmit = vi.fn();
    container.addEventListener("submit", nativeSubmit);
    renderComposer(onSubmit);

    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    if (!textarea) throw new Error("The composer textarea was not rendered.");
    const enter = new KeyboardEvent("keydown", {
      bubbles: true,
      cancelable: true,
      key: "Enter",
    });
    textarea.dispatchEvent(enter);

    expect(onSubmit).toHaveBeenCalledOnce();
    expect(enter.defaultPrevented).toBe(true);
    expect(nativeSubmit).not.toHaveBeenCalled();
  });

  it("highlights detected personal information and requires confirmation", () => {
    const onSubmit = vi.fn();
    renderComposer(onSubmit, "Email me at ada@example.com");

    expect(container.querySelector(".composer-overlay mark")?.textContent).toBe("ada@example.com");
    expect(container.querySelector('[role="alert"]')?.textContent).toContain(
      "Possible personal information detected",
    );

    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    const checkbox = container.querySelector<HTMLInputElement>('.pii-warning input[type="checkbox"]');
    const sendButton = container.querySelector<HTMLButtonElement>(".send-button");
    if (!textarea || !checkbox || !sendButton) throw new Error("PII confirmation controls are missing.");
    expect(sendButton.disabled).toBe(true);

    textarea.dispatchEvent(new KeyboardEvent("keydown", {
      bubbles: true,
      cancelable: true,
      key: "Enter",
    }));
    expect(onSubmit).not.toHaveBeenCalled();

    checkbox.click();
    sendButton.click();
    expect(onSubmit).toHaveBeenCalledOnce();
  });

  it("caps pasted text and shows the character count", () => {
    const onChange = vi.fn();
    renderComposer(vi.fn(), "Hello", onChange);

    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    if (!textarea) throw new Error("The composer textarea was not rendered.");
    const valueSetter = Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )?.set;
    if (!valueSetter) throw new Error("The textarea value setter was not found.");
    valueSetter.call(textarea, "x".repeat(501));
    textarea.dispatchEvent(new Event("input", { bubbles: true }));

    expect(onChange).toHaveBeenCalledWith("x".repeat(500));
    renderComposer(vi.fn(), "x".repeat(500), onChange);
    expect(container.querySelector(".character-count")?.textContent).toContain("500 / 500");
  });

  function renderComposer(
    onSubmit: () => void,
    value = "Hello",
    onChange: (value: string) => void = vi.fn(),
  ): void {
    flushSync(() => {
      root.render(
        <Composer
          disabled={false}
          messageHint=""
          mobile={false}
          onChange={onChange}
          onStop={vi.fn()}
          onSubmit={onSubmit}
          privacyNotice="Messages go to third-party AI services and are stored for review for up to 30 days."
          remainingSeconds={0}
          streaming={false}
          value={value}
        />,
      );
    });
  }
});
