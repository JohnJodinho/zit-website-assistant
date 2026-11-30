import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installLoader } from "./loader";

const apiUrl = "https://api.example.invalid";
const widgetUrl = "https://widget.example.invalid";
const computedStyleDescriptor = Object.getOwnPropertyDescriptor(window, "getComputedStyle");
let mobileViewport = false;

function configResponse(enabled = true): Response {
  return Response.json({
    enabled,
    rollout_percent: 100,
    maintenance_message: "",
    privacy_notice:
      "Please don't share private information. Your message is sent to third-party AI services and stored for review for up to 30 days. Our warning may not catch everything.",
  });
}

describe("installLoader", () => {
  beforeEach(() => {
    document.body.replaceChildren();
    window.sessionStorage.clear();
    mobileViewport = false;
    Object.defineProperty(window, "getComputedStyle", {
      configurable: true,
      value: () => ({ getPropertyValue: () => mobileViewport ? "mobile" : "desktop" }),
    });
  });

  afterEach(() => {
    if (computedStyleDescriptor) {
      Object.defineProperty(window, "getComputedStyle", computedStyleDescriptor);
    } else {
      Reflect.deleteProperty(window, "getComputedStyle");
    }
  });

  it("shows a launcher in an isolated Shadow DOM and waits to create its iframe", async () => {
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });

    expect(handle).not.toBeNull();
    expect(handle?.host.shadowRoot?.querySelector(".launcher")).not.toBeNull();
    expect(handle?.host.shadowRoot?.querySelector("style")).not.toBeNull();
    expect(document.querySelector(".launcher")).toBeNull();
    expect(handle?.iframe).toBeNull();
  });

  it("creates a sandboxed iframe on open and returns focus on a valid close message", async () => {
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });
    const launcher = handle?.launcher;
    expect(launcher).toBeDefined();
    launcher?.click();

    const iframe = handle?.iframe;
    if (!iframe) throw new Error("The loader did not create an iframe.");
    expect(iframe?.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin allow-popups");
    expect(iframe?.hasAttribute("allow")).toBe(false);
    expect(iframe?.getAttribute("referrerpolicy")).toBe("no-referrer");

    window.dispatchEvent(new MessageEvent("message", {
      data: { type: "zit:close" },
      origin: widgetUrl,
      source: iframe.contentWindow,
    }));

    expect(launcher?.hidden).toBe(false);
    expect(handle?.host.shadowRoot?.activeElement).toBe(launcher);
    handle?.destroy();
  });

  it("waits for the iframe load before messaging it, then opens it on later visits", async () => {
    const sameOriginWidgetUrl = `${window.location.origin}/widget`;
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl: sameOriginWidgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });
    if (!handle) throw new Error("The loader did not install.");

    handle.launcher.click();
    const iframe = handle.iframe;
    if (!iframe) throw new Error("The loader did not create an iframe.");
    Object.defineProperty(iframe, "contentWindow", { configurable: true, value: window });
    const postMessage = vi.spyOn(window, "postMessage");

    mobileViewport = true;
    window.dispatchEvent(new Event("resize"));
    expect(postMessage).not.toHaveBeenCalled();

    iframe.dispatchEvent(new Event("load"));
    expect(postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ type: "zit:init", mode: "mobile" }),
      window.location.origin,
    );

    mobileViewport = false;
    window.dispatchEvent(new Event("resize"));
    window.dispatchEvent(new MessageEvent("message", {
      data: { type: "zit:close" },
      origin: window.location.origin,
      source: iframe.contentWindow,
    }));
    handle.launcher.click();

    expect(postMessage).toHaveBeenLastCalledWith(
      { type: "zit:open" },
      window.location.origin,
    );
    handle.destroy();
  });

  it("ignores messages from an unexpected origin", async () => {
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });
    handle?.launcher.click();
    const iframe = handle?.iframe;
    if (!iframe) throw new Error("The loader did not create an iframe.");

    window.dispatchEvent(new MessageEvent("message", {
      data: { type: "zit:close" },
      origin: "https://attacker.example",
      source: iframe.contentWindow,
    }));

    expect(handle?.host.shadowRoot?.querySelector(".frame-shell")?.hasAttribute("hidden")).toBe(false);
    handle?.destroy();
  });

  it("keeps panel mode tied to the host viewport, not iframe messages", async () => {
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });
    if (!handle) throw new Error("The loader did not install.");
    handle.launcher.click();
    const iframe = handle.iframe;
    if (!iframe) throw new Error("The loader did not create an iframe.");
    const panel = handle.host.shadowRoot?.querySelector<HTMLDivElement>(".frame-shell");
    if (!panel) throw new Error("The loader did not create its panel.");

    expect(panel.dataset.mode).toBe("desktop");
    window.dispatchEvent(new MessageEvent("message", {
      data: { type: "zit:mode", mode: "mobile" },
      origin: widgetUrl,
      source: iframe.contentWindow,
    }));
    expect(panel.dataset.mode).toBe("desktop");

    mobileViewport = true;
    window.dispatchEvent(new Event("resize"));
    expect(panel.dataset.mode).toBe("mobile");
    mobileViewport = false;
    window.dispatchEvent(new Event("resize"));
    expect(panel.dataset.mode).toBe("desktop");
    handle.destroy();
  });

  it("shows the dismissible teaser once after the delay", async () => {
    vi.useFakeTimers();
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(),
    });

    await vi.advanceTimersByTimeAsync(8_000);
    const teaser = handle?.host.shadowRoot?.querySelector(".teaser");
    expect(teaser?.hasAttribute("hidden")).toBe(false);
    teaser?.querySelector("button")?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(teaser?.hasAttribute("hidden")).toBe(true);
    expect(window.sessionStorage.getItem("zit-widget-teaser-dismissed")).toBe("true");
    handle?.destroy();
    vi.useRealTimers();
  });

  it("does not render a launcher when the assistant is disabled", async () => {
    const handle = await installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher: async () => configResponse(false),
    });

    expect(handle).toBeNull();
    expect(document.querySelector("[data-zit-assistant-loader]")).toBeNull();
  });

  it("leaves no launcher when the host config endpoint is unreachable", async () => {
    const fetcher: typeof fetch = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });

    await expect(installLoader({
      document,
      window,
      apiUrl,
      widgetUrl,
      position: "right",
      fetcher,
    })).rejects.toThrow("Failed to fetch");
    expect(document.querySelector("[data-zit-assistant-loader]")).toBeNull();
  });
});
