// Shared UI pieces: a styled confirm / input dialog, a popup menu, undoable deletes and clipboard copy.
import { $, h, icon } from "./dom.js";
import { toast } from "./toast.js";
import { copyText as copyToClipboard } from "../features/share.js";

// ------------------------------------------------------------------ dialog
/**
 * Show a modal dialog. Resolves to { ok, value, checked }.
 *   ask({ title, body, confirm: "Delete", danger: true, input: { value, label, multiline }, check: "Also …" })
 */
export function ask({ title, body = "", confirm = "OK", cancel = "Cancel", danger = false, input = null, check = null }) {
  const dlg = $("askDialog");
  const box = dlg.querySelector(".ask-body");
  box.innerHTML = "";
  box.append(h("h2", { id: "askTitle", text: title }));
  if (body) box.append(h("p", { text: body }));
  let field = null, checkbox = null;
  if (input) {
    const attrs = { class: "ask-input", "aria-label": input.label || title, value: input.multiline ? null : (input.value ?? "") };
    field = input.multiline ? h("textarea", { ...attrs, rows: 4 }) : h("input", { ...attrs, type: input.type || "text" });
    if (input.multiline) field.value = input.value ?? "";
    box.append(field);
  }
  if (check) {
    checkbox = h("input", { type: "checkbox" });
    box.append(h("label", { class: "check ask-check" }, checkbox, h("span", { text: check })));
  }
  const ok = h("button", { type: "submit", class: `btn ${danger ? "danger-solid" : "primary"}`, text: confirm, value: "ok" });
  const no = h("button", { type: "button", class: "btn", text: cancel });
  box.append(h("div", { class: "ask-actions" }, no, ok));
  return new Promise((resolve) => {
    let done = false;
    const finish = (yes) => {
      if (done) return;
      done = true;
      const value = field ? field.value.trim() : undefined;
      dlg.close();
      resolve({ ok: yes && (!field || !!value), value, checked: checkbox ? checkbox.checked : false });
    };
    no.onclick = () => finish(false);
    dlg.querySelector("form").onsubmit = (e) => { e.preventDefault(); finish(true); };
    dlg.oncancel = (e) => { e.preventDefault(); finish(false); };
    if (field && input.multiline) field.onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) finish(true); };
    dlg.showModal();
    (field || (danger ? no : ok)).focus();
    if (field && !input.multiline) field.select();
  });
}

// ------------------------------------------------------------------ popup menu
let openMenu = null;

/** items: [{ label, icon, run, danger, disabled }] or "sep". Opens next to `anchor`. */
export function menu(anchor, items) {
  closeMenu();
  const el = h("div", { class: "menu", role: "menu" });
  for (const it of items) {
    if (it === "sep") { el.append(h("div", { class: "menu-sep", role: "separator" })); continue; }
    const b = h("button", { type: "button", role: "menuitem", class: it.danger ? "danger" : "", disabled: it.disabled || null });
    if (it.icon) b.append(icon(it.icon));
    b.append(h("span", { text: it.label }));
    b.addEventListener("click", () => { closeMenu(); it.run(); });
    el.append(b);
  }
  document.body.append(el);
  const r = anchor.getBoundingClientRect();
  const w = el.offsetWidth, hgt = el.offsetHeight;
  let left = Math.min(r.right - w, window.innerWidth - w - 8);
  left = Math.max(8, left);
  let top = r.bottom + 6;
  if (top + hgt > window.innerHeight - 8) top = Math.max(8, r.top - hgt - 6);
  el.style.left = `${left}px`;
  el.style.top = `${top}px`;
  anchor.setAttribute("aria-expanded", "true");
  const buttons = [...el.querySelectorAll("button:not([disabled])")];
  buttons[0]?.focus();
  el.addEventListener("keydown", (e) => {
    const i = buttons.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); buttons[(i + 1) % buttons.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); buttons[(i - 1 + buttons.length) % buttons.length].focus(); }
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeMenu(); anchor.focus(); }
  });
  openMenu = { el, anchor };
  setTimeout(() => document.addEventListener("pointerdown", outside, true), 0);
}

function outside(e) {
  if (openMenu && !openMenu.el.contains(e.target) && !openMenu.anchor.contains(e.target)) closeMenu();
}

export function closeMenu() {
  if (!openMenu) return;
  openMenu.anchor.setAttribute("aria-expanded", "false");
  openMenu.el.remove();
  openMenu = null;
  document.removeEventListener("pointerdown", outside, true);
}

/** A "⋯" button that opens `items()` (a function, so the menu reflects the current state). */
export function moreButton(label, items, extra = {}) {
  const b = h("button", { type: "button", class: "icon-btn more", "aria-label": label, title: label, "aria-haspopup": "menu",
    "aria-expanded": "false", ...extra });
  b.append(icon("more"));
  b.addEventListener("click", (e) => { e.stopPropagation(); if (openMenu?.anchor === b) closeMenu(); else menu(b, items()); });
  return b;
}

// ------------------------------------------------------------------ undoable delete
const pending = new Set();

/**
 * Hide something now and really delete it a few seconds later, unless the user taps Undo.
 *   undoable({ message, hide, restore, commit })  — commit() returns a promise
 */
export function undoable({ message, hide, restore, commit, delay = 6000 }) {
  hide();
  const job = { done: false, run: null };
  const close = toast(message, { type: "info", timeout: delay, action: { label: "Undo", run: () => {
    if (job.done) return;
    job.done = true;
    clearTimeout(job.timer);
    pending.delete(job);
    restore();
  } } });
  job.run = async () => {
    if (job.done) return;
    job.done = true;
    pending.delete(job);
    try { await commit(); } catch (e) { restore(); toast("Couldn't delete: " + e.message, { type: "error" }); }
  };
  job.timer = setTimeout(() => { close(); job.run(); }, delay);
  pending.add(job);
}

// leaving the page: finish the pending deletes now instead of losing them
window.addEventListener("pagehide", () => { for (const job of [...pending]) job.run(); });

// ------------------------------------------------------------------ clipboard
export async function copyText(text, what = "Copied") {
  if (await copyToClipboard(text)) toast(what, { type: "ok", timeout: 1500 });
  else toast("Couldn't copy (the browser blocked the clipboard)", { type: "error" });
}
