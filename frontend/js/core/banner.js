// The status strip under the header: reconnecting, model loading, errors.
import { $, h } from "./dom.js";
import { toast } from "./toast.js";

const banners = {};
let errorShown = false;

export function showBanner(key, text, kind = "", action = null) {
  banners[key] = { text, kind, action };
  render();
}

export function hideBanner(key) { delete banners[key]; render(); }

function render() {
  const b = $("banner");
  const entry = banners.reconnect || banners.error || banners.load;
  if (!entry) { b.hidden = true; return; }
  b.hidden = false;
  b.className = `banner ${entry.kind}`;
  b.innerHTML = "";
  b.append(h("span", { html: entry.text }));
  if (entry.progress !== undefined) b.append(h("span", { class: "bar" }, h("i", { style: `width:${entry.progress}%` })));
  if (entry.action) b.append(h("button", { type: "button", class: "btn small", text: entry.action.label, onclick: entry.action.run }));
}

/** Model loading progress from /api/health. Returns true once everything has loaded (or failed). */
export function showLoad(load) {
  if (!load) return false;
  const parts = ["stt", "tts", "rag"];
  const mark = (s) => (s === "ready" ? "✓" : s === "error" ? "✗" : "…");
  const ready = parts.filter((p) => load[p] === "ready" || load[p] === "error").length;
  const detail = (load.detail && load.detail.stt) || {};
  const sttDetail = Object.entries(detail).map(([k, v]) => `${k} ${mark(v)}`).join(", ");
  if (ready < parts.length) {
    banners.load = { text: `Loading models — STT ${mark(load.stt)}${sttDetail ? ` (${sttDetail})` : ""} · TTS ${mark(load.tts)} · Documents ${mark(load.rag)}`,
      kind: "", progress: Math.round((ready / parts.length) * 100) };
  } else delete banners.load;
  if (load.errors && load.errors.length) {
    $("healthInfo").textContent = "Errors: " + load.errors.join(" | ");
    if (!errorShown) { toast("Some models failed to load: " + load.errors.join(" | "), { type: "error", timeout: 12000 }); errorShown = true; }
  }
  render();
  return ready === parts.length;
}
