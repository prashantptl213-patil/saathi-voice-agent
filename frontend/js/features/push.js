// Reminder notifications when Saathi isn't open (Web Push). The server side is backend/services/push.py; the service worker
// (sw.js) shows the notification and handles "Snooze 10 min".
import { api } from "../core/api.js";
import { inApp } from "./android.js";

function keyBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export const supported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

async function registration() {
  return navigator.serviceWorker.getRegistration().then((r) => r || navigator.serviceWorker.ready);
}

/** { supported, permission, subscribed, serverReady, reason } */
export async function status() {
  if (inApp) return { supported: false, reason: "The Android app rings reminders itself, even when this screen is closed." };
  if (!supported()) return { supported: false, reason: "This browser doesn't support notifications. On iPhone, install Saathi to the Home Screen first." };
  const server = await api.pushKey().catch(() => ({ available: false, reason: "Server not reachable" }));
  const reg = await registration().catch(() => null);
  const sub = reg ? await reg.pushManager.getSubscription() : null;
  return { supported: true, permission: Notification.permission, subscribed: !!sub, serverReady: !!server.available,
    reason: server.available ? "" : server.reason };
}

export async function enable() {
  const server = await api.pushKey();
  if (!server.available) throw new Error(server.reason || "Notifications aren't available on this server");
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Notifications are blocked. Allow them in the browser's site settings, then try again.");
  const reg = await registration();
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    // some browsers (or a blocked network) never answer: give a clear message instead of waiting forever
    const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error(
      "The browser's push service didn't answer. Check your internet connection, or try Chrome, Edge or Firefox.")), 20000));
    sub = await Promise.race([reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(server.key) }), timeout]);
  }
  await api.pushSubscribe(sub.toJSON());
}

export async function disable() {
  const reg = await registration();
  const sub = reg && await reg.pushManager.getSubscription();
  if (!sub) return;
  await api.pushUnsubscribe(sub.endpoint).catch(() => {});
  await sub.unsubscribe();
}
