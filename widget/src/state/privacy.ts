const privacyDismissedKey = "zit-widget-privacy-dismissed";

export function readPrivacyDismissed(): boolean {
  try {
    return window.sessionStorage.getItem(privacyDismissedKey) === "true";
  } catch (error) {
    if (isStorageException(error)) return false;
    throw error;
  }
}

export function writePrivacyDismissed(): void {
  try {
    window.sessionStorage.setItem(privacyDismissedKey, "true");
  } catch (error) {
    if (!isStorageException(error)) throw error;
  }
}

function isStorageException(error: unknown): error is DOMException {
  return typeof DOMException !== "undefined" && error instanceof DOMException;
}
