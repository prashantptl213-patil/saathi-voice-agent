// Countdown timers ("5 minute ka timer lagao"). They run in the browser, survive a reload (localStorage),
// show as floating chips with a progress ring, and ring with a chime + notice (+ vibration on phones).
import { cue } from "../voice/cues.js";
import { $, h, iconBtn } from "../core/dom.js";
import { toast } from "../core/toast.js";

const KEY = "saathi.timers";
let timers = load();
let tick = null;
const listeners = new Set();   // e.g. the Timers tab in the drawer

/** Call `fn` whenever timers start, stop or ring. Returns an unsubscribe function. */
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

function load() {
  try { return JSON.parse(localStorage.getItem(KEY) || "[]").filter((t) => t.end > Date.now() - 60000); } catch { return []; }
}
function save() { try { localStorage.setItem(KEY, JSON.stringify(timers)); } catch { /* private mode */ } }

export function fmt(ms) {
  const s = Math.max(0, Math.ceil(ms / 1000));
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  const p = (n) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${mm}:${p(ss)}`;
}

export function start(seconds, label = "") {
  const t = { id: Date.now() + Math.random(), end: Date.now() + seconds * 1000, total: seconds * 1000, label };
  timers.push(t);
  save();
  render();
  return t;
}

export function cancel(id) {
  timers = timers.filter((t) => t.id !== id);
  save();
  render();
}

export function cancelAll() {
  const n = timers.length;
  timers = [];
  save();
  render();
  return n;
}

export const active = () => timers.slice();

function ring(t) {
  timers = timers.filter((x) => x.id !== t.id);
  save();
  cue("chime");
  setTimeout(() => cue("chime"), 900);
  try { navigator.vibrate?.([300, 150, 300]); } catch { /* not supported */ }
  toast(`⏱ Time's up${t.label ? `: ${t.label}` : ""}!`, { type: "reminder", timeout: 0 });
  if (document.hidden) notify(`Time's up${t.label ? `: ${t.label}` : ""}`);
}

// A system notification when Saathi is in the background. Through the service worker where there is one
// (Android Chrome only shows them that way), else the page's own Notification.
async function notify(body) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const opts = { body, icon: "/static/icons/icon-192.png", badge: "/static/icons/monochrome-512.png", tag: "saathi-timer",
    renotify: true, requireInteraction: true, vibrate: [300, 150, 300], data: { url: "/" } };
  try {
    const reg = await navigator.serviceWorker?.getRegistration();
    if (reg) { await reg.showNotification("Saathi timer", opts); return; }
  } catch { /* fall through */ }
  try { new Notification("Saathi timer", opts); } catch { /* not allowed here */ }
}

// Background tabs only run timers about once a minute: check again the moment the page is visible.
document.addEventListener("visibilitychange", () => { if (!document.hidden && timers.length) update(); });

function render() {
  const box = $("timers");
  if (!box) return;
  box.replaceChildren(...timers.map((t) => {
    const chip = h("div", { class: "timer-chip", dataset: { id: t.id }, role: "timer", "aria-label": `Timer ${t.label || ""}` },
      h("span", { class: "t-ring", "aria-hidden": "true" }),
      h("span", { class: "t-text" }, h("b", { class: "t-left", text: fmt(t.end - Date.now()) }),
        h("small", { text: t.label || "Timer" })),
      iconBtn("x", `Cancel timer ${t.label || ""}`, () => cancel(t.id), { class: "icon-btn" }));
    return chip;
  }));
  box.hidden = !timers.length;
  listeners.forEach((fn) => fn(timers.slice()));
  clearInterval(tick);
  if (timers.length) { update(); tick = setInterval(update, 250); }
}

function update() {
  const now = Date.now();
  for (const t of timers.slice()) {
    if (t.end <= now) { ring(t); render(); return; }
    const chip = $("timers").querySelector(`[data-id="${t.id}"]`);
    if (!chip) continue;
    chip.querySelector(".t-left").textContent = fmt(t.end - now);
    chip.style.setProperty("--p", String(1 - (t.end - now) / t.total));
  }
}

export function init() { render(); }
