// Toast notifications.
import { $, h, iconBtn } from "./dom.js";

export function toast(message, { type = "info", timeout = 5000, action = null } = {}) {
  const box = $("toasts");
  const el = h("div", { class: `toast ${type}`, role: type === "error" ? "alert" : "status" });
  const body = h("div", { class: "t-body", text: message });
  el.append(body);
  if (action) el.append(h("button", { type: "button", class: "btn small", text: action.label, onclick: () => { action.run(); close(); } }));
  el.append(iconBtn("x", "Dismiss notification", () => close()));
  box.append(el);
  let timer = timeout ? setTimeout(close, timeout) : null;
  el.addEventListener("mouseenter", () => clearTimeout(timer));
  el.addEventListener("mouseleave", () => { if (timeout) timer = setTimeout(close, 2000); });
  function close() { clearTimeout(timer); el.remove(); }
  while (box.children.length > 4) box.firstElementChild.remove();
  return close;
}
