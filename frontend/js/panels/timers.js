// Timers tab: running timers with live countdowns, plus one-tap starts. The timers themselves live in
// features/timers.js (they also float above the message box).
import { $, h, iconBtn } from "../core/dom.js";
import * as timers from "../features/timers.js";
import { renderList } from "./common.js";

let tick = null;

function render(list = timers.active()) {
  $("timerCount").textContent = list.length ? String(list.length) : "";
  renderList($("timerList"), list, (t) => h("li", { class: "item timer-item", dataset: { id: t.id } },
    h("div", { class: "item-main" },
      h("b", { class: "t-left", text: timers.fmt(t.end - Date.now()) }),
      h("small", { text: t.label || "Timer" })),
    h("div", { class: "item-actions" },
      iconBtn("x", `Cancel timer ${t.label || ""}`, () => timers.cancel(t.id), { class: "icon-btn" }))),
  "No timers running.");
  clearInterval(tick);
  if (list.length) tick = setInterval(update, 500);
}

function update() {
  if (!$("timerList").isConnected || $("panel-timers").hidden) return;
  for (const t of timers.active()) {
    const el = $("timerList").querySelector(`[data-id="${t.id}"] .t-left`);
    if (el) el.textContent = timers.fmt(t.end - Date.now());
  }
}

export function renderTimers() { render(); }

export function bindTimers() {
  timers.subscribe(render);
  $("panel-timers").querySelectorAll("[data-min]").forEach((b) =>
    b.addEventListener("click", () => timers.start(Number(b.dataset.min) * 60, `${b.dataset.min} min`)));
  render();
}
