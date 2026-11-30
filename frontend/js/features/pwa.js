// PWA + phone helpers: service worker, install prompt, screen wake lock, microphone permission screens.
import { $ } from "../core/dom.js";
import { prefs, savePrefs } from "../core/state.js";
import { inApp } from "./android.js";

// ------------------------------------------------------------------ where are we running?
// A Trusted Web Activity (the Android app) opens start_url "/?source=twa" with referrer android-app://<package>.
const params = new URLSearchParams(location.search);
try {
  if (params.get("source") === "twa" || document.referrer.startsWith("android-app://")) sessionStorage.setItem("saathi.twa", "1");
} catch (_) { /* storage blocked */ }
export const isTwa = (() => { try { return sessionStorage.getItem("saathi.twa") === "1"; } catch (_) { return false; } })();
export const isStandalone = inApp || isTwa || matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
export const isAndroid = /Android/i.test(navigator.userAgent);
if (isStandalone) document.documentElement.classList.add("standalone");

// ------------------------------------------------------------------ service worker
/** `onUpdate(apply)` is called when a new version is installed and waiting; apply() switches and reloads. */
export function registerServiceWorker(onUpdate = null) {
  if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
  window.addEventListener("load", async () => {
    let reg;
    try { reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" }); }
    catch (e) { console.warn("service worker failed", e); return; }
    const hadController = !!navigator.serviceWorker.controller;   // false on the very first visit
    const offer = (worker) => onUpdate && onUpdate(() => worker.postMessage({ type: "SKIP_WAITING" }));
    if (reg.waiting && hadController) offer(reg.waiting);
    reg.addEventListener("updatefound", () => {
      const w = reg.installing;
      w?.addEventListener("statechange", () => { if (w.state === "installed" && hadController) offer(w); });
    });
    let reloading = false;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (hadController && !reloading) { reloading = true; location.reload(); }
    });
    // a long-open tab looks for a new version when it comes back to the front
    document.addEventListener("visibilitychange", () => { if (!document.hidden) reg.update().catch(() => {}); });
  });
}

// ------------------------------------------------------------------ "Install app" button
let deferredInstall = null;
export function initInstall() {
  const btn = $("installBtn");
  if (!btn) return;
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();          // show our own button instead of the mini-infobar
    deferredInstall = e;
    btn.hidden = isStandalone;
  });
  window.addEventListener("appinstalled", () => { btn.hidden = true; deferredInstall = null; });
  btn.addEventListener("click", async () => {
    if (!deferredInstall) return;
    deferredInstall.prompt();
    await deferredInstall.userChoice.catch(() => null);
    deferredInstall = null;
    btn.hidden = true;
  });
}

// ------------------------------------------------------------------ keep the screen on during voice mode
let wakeLock = null, wantAwake = false, releaseTimer = null;
async function acquire() {
  if (!("wakeLock" in navigator) || wakeLock || document.visibilityState !== "visible") return;
  try {
    wakeLock = await navigator.wakeLock.request("screen");
    wakeLock.addEventListener("release", () => { wakeLock = null; });
  } catch (_) { /* battery saver or not allowed: fine */ }
}
/** active=true while voice mode is open and something is happening; idle for 60 s releases the lock. */
export function keepAwake(active) {
  clearTimeout(releaseTimer);
  if (active) { wantAwake = true; acquire(); return; }
  releaseTimer = setTimeout(() => {
    wantAwake = false;
    if (wakeLock) wakeLock.release().catch(() => {});
  }, 60000);
}
export function releaseAwake() {
  clearTimeout(releaseTimer);
  wantAwake = false;
  if (wakeLock) wakeLock.release().catch(() => {});
}
// the browser drops the lock when the tab is hidden; take it back when the user returns
document.addEventListener("visibilitychange", () => { if (wantAwake && document.visibilityState === "visible") acquire(); });

// ------------------------------------------------------------------ microphone permission
async function micState() {
  try { return (await navigator.permissions.query({ name: "microphone" })).state; } catch (_) { return "prompt"; }
}

function deniedSteps() {
  if (isTwa || (isAndroid && isStandalone)) {
    return [
      "Open your phone's <b>Settings → Apps → Saathi → Permissions → Microphone</b> and choose <b>Allow</b>.",
      "If it still doesn't work: <b>Settings → Apps → Chrome → Permissions → Microphone → Allow</b> (the app runs on Chrome).",
      "Then in Chrome: <b>⋮ → Settings → Site settings → Microphone</b>, find this site, and set it to <b>Allow</b>.",
      "Come back to Saathi and tap the mic again.",
    ];
  }
  if (isAndroid) {
    return [
      "Tap the <b>lock / settings icon</b> left of the address bar → <b>Permissions</b> → <b>Microphone</b> → <b>Allow</b>.",
      "If Chrome itself has no mic access: <b>Settings → Apps → Chrome → Permissions → Microphone → Allow</b>.",
      "Reload the page and tap the mic again.",
    ];
  }
  return [
    "Click the <b>lock icon</b> (or the settings icon) at the left of the address bar.",
    "Set <b>Microphone</b> to <b>Allow</b>, then reload the page.",
    "Also check your system settings allow the browser to use the microphone.",
  ];
}

function showDialog(kind) {
  const dlg = $("permDialog");
  if (!dlg) return Promise.resolve(false);
  const denied = kind === "denied";
  $("permTitle").textContent = denied ? "Microphone is blocked" : "Talk to Saathi";
  $("permText").innerHTML = denied
    ? "Saathi can't hear you because microphone access was turned off. Here's how to turn it back on:"
    : "To hear you, Saathi needs your microphone. Audio is used only while the mic button is on. It goes " +
      "straight to your Saathi server to be turned into text, and it isn't stored or recorded.";
  const ol = $("permSteps");
  ol.innerHTML = denied ? deniedSteps().map((s) => `<li>${s}</li>`).join("") : "";
  ol.hidden = !denied;
  $("permAllow").textContent = denied ? "Try again" : "Allow microphone";
  $("permLater").textContent = denied ? "Close" : "Not now";
  return new Promise((resolve) => {
    const done = (ok) => {
      $("permAllow").onclick = $("permLater").onclick = null;
      dlg.onclose = null;
      if (dlg.open) dlg.close();
      resolve(ok);
    };
    $("permAllow").onclick = () => done(true);
    $("permLater").onclick = () => done(false);
    dlg.onclose = () => done(false);  // Esc
    dlg.showModal();
  });
}

/** Call before the first getUserMedia. Resolves true when it's OK to ask the browser for the mic. */
export async function ensureMicPermission() {
  const state = await micState();
  if (state === "granted") return true;
  if (state === "denied") { await showDialog("denied"); return (await micState()) !== "denied"; }
  if (prefs.mic_intro_seen) return true;
  const ok = await showDialog("intro");
  if (ok) savePrefs({ mic_intro_seen: true });
  return ok;
}

/** Call when getUserMedia failed. Returns true if it was a permission problem (and the help was shown). */
export async function handleMicError(err) {
  const denied = /denied|NotAllowed|Permission|SecurityError/i.test(String(err && (err.name || err.message)));
  if (denied) await showDialog("denied");
  return denied;
}
