// Small helpers shared by the drawer panels.
import { h } from "../core/dom.js";

export function renderList(el, items, render, empty) {
  el.innerHTML = "";
  if (!items.length) { el.append(h("li", { class: "empty-li", text: empty })); return; }
  for (const it of items) el.append(render(it));
}

export const itemActions = (...buttons) => h("div", { class: "item-actions" }, ...buttons);
