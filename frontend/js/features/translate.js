// Translate mode bar. The mode itself lives in the server session (backend/ws/session.py).
import { $ } from "../core/dom.js";
import { app } from "../core/state.js";
import { toast } from "../core/toast.js";

const LABEL = { auto: "Hindi ⇄ English", en: "Into English", hi: "Into Hindi" };
let send = () => false;

export function setTranslate(target) {
  if (!send({ type: "translate", target })) { toast("Not connected to the server", { type: "error" }); return; }
  toast(target ? `Translate mode: ${LABEL[target]}` : "Translate mode off", { type: "ok", timeout: 1800 });
}

export function render() {
  const on = !!app.translate;
  $("translateBar").hidden = !on;
  if (on) $("translateTarget").value = app.translate;
  $("input").placeholder = on ? "Type or say something to translate…"
    : matchMedia("(max-width: 480px)").matches ? "Ask Saathi…" : "Ask Saathi in Hinglish, Hindi, or English…";
}

export function menuItem() {
  return app.translate
    ? { label: "Exit translate mode", icon: "x", run: () => setTranslate(null) }
    : { label: "Translate mode (Hindi ⇄ English)", icon: "wave", run: () => setTranslate("auto") };
}

export function init(sendFn) {
  send = sendFn;
  $("translateTarget").addEventListener("change", (e) => setTranslate(e.target.value));
  $("translateExit").addEventListener("click", () => setTranslate(null));
}
