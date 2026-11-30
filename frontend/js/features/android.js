// Hooks for the native Android app (android/). It loads this page in a WebView, adds "SaathiAndroid" to the
// user agent and exposes window.SaathiApp. In a normal browser everything here is a no-op.
export const inApp = /SaathiAndroid/.test(navigator.userAgent);

const bridge = () => (inApp && window.SaathiApp) || null;

/** The app keeps its own alarms for reminders; tell it to sync. */
export function remindersChanged() {
  try { bridge()?.remindersChanged(); } catch { /* old app version */ }
}

/** Open a phone app from the Saathi Android app. True if it opened (false: not installed, or not in the app). */
export function openApp({ key, pkg, name }) {
  try { return !!bridge()?.openApp(key || "", pkg || "", name || ""); } catch { return false; }   // old app: no openApp
}

export function changeServer() {
  try { bridge()?.changeServer(); } catch { /* old app version */ }
}
