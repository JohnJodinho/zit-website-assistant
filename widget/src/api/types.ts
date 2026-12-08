export type ApiConfig = {
  enabled: boolean;
  rollout_percent: number;
  maintenance_message: string;
  privacy_notice: string;
};

export type ApiLink = {
  label: string;
  url: string;
};

export type ApiContactAction = {
  kind: "email" | "phone" | "whatsapp";
  label: string;
  url: string;
};

export type ChatMeta = {
  request_id: string;
  release: string | null;
  path: string;
  intent: string[];
  links: Record<string, ApiLink>;
  contact?: ApiContactAction[];
  degraded: boolean;
};

export type ChatDone = {
  finish: string;
  actions: unknown[];
  degraded: boolean;
};

export type SseEvent =
  | { event: "ping"; data: Record<string, never> }
  | { event: "meta"; data: ChatMeta }
  | { event: "delta"; data: { t: string } }
  | { event: "error"; data: { code: string } }
  | { event: "done"; data: ChatDone };

export type ClientEventName = "response_error" | "feedback_submitted";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly traceId: string | null;

  constructor(status: number, code: string, traceId: string | null) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isApiConfig(value: unknown): value is ApiConfig {
  return (
    isRecord(value) &&
    typeof value.enabled === "boolean" &&
    typeof value.rollout_percent === "number" &&
    typeof value.maintenance_message === "string" &&
    typeof value.privacy_notice === "string"
  );
}

export function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return (
      (url.protocol === "https:" || url.protocol === "http:") &&
      url.username === "" &&
      url.password === ""
    );
  } catch {
    return false;
  }
}

export function isApiLink(value: unknown): value is ApiLink {
  return (
    isRecord(value) &&
    typeof value.label === "string" &&
    value.label.length > 0 &&
    typeof value.url === "string" &&
    isHttpUrl(value.url)
  );
}

function isApiContactAction(value: unknown): value is ApiContactAction {
  if (
    !isRecord(value) ||
    typeof value.label !== "string" ||
    value.label.length === 0 ||
    typeof value.url !== "string"
  ) {
    return false;
  }
  if (value.kind === "email") {
    return /^mailto:[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/i.test(value.url);
  }
  if (value.kind === "phone") return /^tel:\+[1-9]\d{7,14}$/.test(value.url);
  return value.kind === "whatsapp" && /^https:\/\/wa\.me\/\d{8,15}$/.test(value.url);
}

export function isChatMeta(value: unknown): value is ChatMeta {
  return isRecord(value) && hasValidChatMetaFields(value);
}

function hasValidChatMetaFields(value: Record<string, unknown>): value is Record<string, unknown> & ChatMeta {
  return (
    typeof value.request_id === "string" &&
    typeof value.path === "string" &&
    isNullableString(value.release) &&
    isStringArray(value.intent) &&
    isLinkMap(value.links) &&
    isContactList(value.contact) &&
    typeof value.degraded === "boolean"
  );
}

function isNullableString(value: unknown): value is string | null {
  return typeof value === "string" || value === null;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item: unknown) => typeof item === "string");
}

function isLinkMap(value: unknown): value is Record<string, ApiLink> {
  return isRecord(value) && Object.values(value).every(isApiLink);
}

function isContactList(value: unknown): value is ApiContactAction[] | undefined {
  return (
    value === undefined ||
    (Array.isArray(value) && value.every(isApiContactAction))
  );
}

export function isChatDone(value: unknown): value is ChatDone {
  return (
    isRecord(value) &&
    typeof value.finish === "string" &&
    Array.isArray(value.actions) &&
    typeof value.degraded === "boolean"
  );
}
