// Web executor for voice actions: one predefined handler per action in backend/actions/registry.py.
// Never runs eval or injects scripts; it only clicks, types, scrolls and toggles what is already on the page.
//
// run(name, args) -> { status: "ok" | "error" | "ambiguous" | "not_found", detail?, options?, text?, count? }
// App-specific behaviour (theme, panels, search box...) comes from hooks passed to configure().
// Adding an action = a registry entry on the server + one handler below.
import * as android from "../features/android.js";
import * as timers from "../features/timers.js";
import * as contacts from "./contacts.js";
import * as device from "./device.js";
import { DEVICE, parse } from "./intents.js";
import { displayName, findElement } from "./lookup.js";

let hooks = {};
const undoStack = [];
const view = { font: "medium", zoom: 100 };
const FONT_SCALE = { small: 0.9, medium: 1, large: 1.15 };

export function configure(h) {
  hooks = h || {};
  if (hooks.fontSize && FONT_SCALE[hooks.fontSize]) view.font = hooks.fontSize;
  applyView();
}

function remember(name, revert) {
  undoStack.push({ name, revert });
  if (undoStack.length > 20) undoStack.shift();
}

const ok = (extra = {}) => ({ status: "ok", ...extra });
const notFound = () => ({ status: "not_found" });

// ---------------------------------------------------------------- finding elements
const byId = (id) => document.getElementById(id);

function visible(el) {
  if (el.disabled || el.closest("[hidden], [inert], [aria-hidden='true']")) return false;
  return el.getClientRects().length > 0;
}

const SELECTORS = {
  clickable: "button, a[href], [role='button'], [role='link'], [role='tab'], [role='menuitem'], summary, " +
    "input[type='button'], input[type='submit'], label[for]",
  field: "input:not([type]), input[type='text'], input[type='email'], input[type='search'], input[type='tel'], " +
    "input[type='url'], input[type='number'], input[type='password'], input[type='date'], textarea, [contenteditable='true']",
  select: "select",
  checkbox: "input[type='checkbox'], [role='switch'], [role='checkbox']",
  tab: "[role='tab']",
  section: "h1, h2, h3, h4, h5, h6, [role='heading'], legend, section[aria-label], [role='region'][aria-label], aside[aria-label]",
  nav: "a[href], [role='tab'], [role='link'], nav button",
  form: "form",
};

function candidates(kind) {
  return [...document.querySelectorAll(SELECTORS[kind])].filter(visible);
}

function find(kind, label) {
  return findElement(label, candidates(kind), { byId });
}

// ---------------------------------------------------------------- changing values like a user would
function setValue(el, value) {
  if (el.isContentEditable) { el.textContent = value; }
  else {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);  // works with framework-controlled inputs
  }
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

function getValue(el) { return el.isContentEditable ? el.textContent : el.value; }

function fill(label, value, name) {
  const r = find("field", label);
  if (r.status !== "ok") return r;
  const el = r.element, before = getValue(el);
  setValue(el, value);
  remember(name, () => setValue(el, before));
  return ok();
}

function scroller() { return hooks.scroller?.() || document.scrollingElement || document.documentElement; }

function rememberScroll(name) {
  const sc = scroller(), top = sc.scrollTop;
  remember(name, () => sc.scrollTo({ top, behavior: "smooth" }));
}

function applyView() {
  document.body.style.zoom = String(FONT_SCALE[view.font] * view.zoom / 100);
}

function pageText(limit) {
  const t = (hooks.pageText?.() || (document.querySelector("main") || document.body).innerText || "").replace(/\s+\n/g, "\n").trim();
  return t.length > limit ? t.slice(0, limit) + "…" : t;
}

// ---------------------------------------------------------------- handlers
const PAGES = { home: "chat", chat: "chat", chats: "chats", conversations: "chats", history: "chats", notes: "notes",
  reminders: "notes", documents: "documents", docs: "documents", files: "documents", settings: "settings",
  latency: "latency", voice: "voice" };

const HANDLERS = {
  // navigation
  open_page({ page_name }) {
    const key = Object.keys(PAGES).find((k) => String(page_name).toLowerCase().includes(k));
    if (key && hooks.openPage?.(PAGES[key])) return ok();
    const r = find("nav", page_name);
    if (r.status !== "ok") return r;
    r.element.click();
    return ok();
  },
  open_url({ url, name }) {
    if (!/^https?:\/\//i.test(url || "")) return { status: "error", detail: "only http(s) links" };
    const w = window.open(url, "_blank");
    if (w) w.opener = null;
    else hooks.offerLink?.(url, name);  // pop-up blocked: one tap opens it
    return ok({ detail: w ? "opened" : "needs a tap" });
  },
  go_back() { history.back(); return ok(); },
  go_forward() { history.forward(); return ok(); },
  refresh_page() { (hooks.afterReply || ((f) => f()))(() => location.reload()); return ok(); },
  switch_tab({ tab_name }) {
    const r = find("tab", tab_name);
    if (r.status !== "ok") return r;
    r.element.click();
    return ok();
  },
  // interaction
  click_element({ label }) {
    const r = find("clickable", label);
    if (r.status !== "ok") return r;
    r.element.click();
    return ok({ detail: displayName(r.element, byId) });
  },
  fill_field({ field_name, value }) { return fill(field_name, String(value ?? ""), "fill_field"); },
  clear_field({ field_name }) { return fill(field_name, "", "clear_field"); },
  select_option({ field_name, option }) {
    const r = find("select", field_name);
    if (r.status !== "ok") return r;
    const sel = r.element;
    const opts = [...sel.options].map((o) => ({ o, getAttribute: (a) => (a === "name" ? o.value : null), textContent: o.textContent }));
    const pick = findElement(option, opts);
    if (pick.status !== "ok") return pick;
    const before = sel.value;
    sel.value = pick.element.o.value;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    remember("select_option", () => { sel.value = before; sel.dispatchEvent(new Event("change", { bubbles: true })); });
    return ok();
  },
  toggle_checkbox({ field_name, state }) {
    const r = find("checkbox", field_name);
    if (r.status !== "ok") return r;
    const el = r.element;
    const checked = () => (el.type === "checkbox" ? el.checked : el.getAttribute("aria-checked") === "true");
    if (checked() !== (state === "on")) {
      el.click();
      remember("toggle_checkbox", () => el.click());
    }
    return ok();
  },
  scroll({ direction, amount = "medium" }) {
    const sc = scroller();
    rememberScroll("scroll");
    const page = sc.clientHeight || window.innerHeight;
    let top;
    if (amount === "top") top = 0;
    else if (amount === "bottom") top = sc.scrollHeight;
    else top = sc.scrollTop + (direction === "up" ? -1 : 1) * page * ({ small: 0.25, medium: 0.6, large: 1 }[amount] || 0.6);
    sc.scrollTo({ top, behavior: "smooth" });
    return ok();
  },
  scroll_to_section({ section_name }) {
    const r = find("section", section_name);
    if (r.status !== "ok") return r;
    rememberScroll("scroll_to_section");
    r.element.scrollIntoView({ behavior: "smooth", block: "start" });
    return ok();
  },
  submit_form({ form_name }) {
    const forms = candidates("form");
    const wrapped = forms.map((f) => ({ f, getAttribute: (a) => f.getAttribute(a), id: f.id, labels: [],
      textContent: f.querySelector("h1, h2, h3, legend")?.textContent || "" }));
    const r = forms.length === 1 ? { status: "ok", element: wrapped[0] } : findElement(form_name, wrapped, { byId });
    if (r.status !== "ok") return r;
    r.element.f.requestSubmit();
    return ok();
  },
  // search
  search({ query }) {
    const input = hooks.searchInput?.() || document.querySelector("input[type='search'], [role='searchbox']");
    if (!input) return notFound();
    hooks.showResults?.();
    const before = input.value;
    setValue(input, query);
    remember("search", () => setValue(input, before));
    return ok();
  },
  filter_results({ field, value }) {
    const sel = find("select", field);
    if (sel.status === "ok") return HANDLERS.select_option({ field_name: field, option: value });
    return fill(field, value, "filter_results");
  },
  sort_results({ field, order }) {
    const r = find("select", "sort");
    if (r.status !== "ok") return r;
    return HANDLERS.select_option({ field_name: "sort", option: `${field} ${order === "desc" ? "descending" : order === "asc" ? "ascending" : ""}`.trim() });
  },
  clear_filters() {
    const input = hooks.searchInput?.() || document.querySelector("input[type='search'], [role='searchbox']");
    let done = false;
    if (input && input.value) { const before = input.value; setValue(input, ""); remember("clear_filters", () => setValue(input, before)); done = true; }
    const btn = findElement("clear filters", candidates("clickable"), { byId, threshold: 0.85 });
    if (btn.status === "ok") { btn.element.click(); done = true; }
    return done ? ok() : notFound();
  },
  open_result({ index }) {
    const items = hooks.results?.() || [...document.querySelectorAll("[data-result], [role='listitem'] a")].filter(visible);
    const el = items[index - 1];
    if (!el) return notFound();
    el.click();
    return ok();
  },
  // page
  read_page_aloud() { return ok({ text: pageText(1200) }); },
  summarize_page() { return ok({ text: pageText(6000) }); },
  zoom({ level }) {
    const before = view.zoom;
    view.zoom = Math.min(200, Math.max(50, Number(level) || 100));
    applyView();
    remember("zoom", () => { view.zoom = before; applyView(); });
    return ok();
  },
  // settings
  set_theme({ mode }) {
    const before = hooks.getTheme?.();
    hooks.setTheme?.(mode);
    remember("set_theme", () => hooks.setTheme?.(before));
    return ok();
  },
  set_language({ language }) {
    const mode = { english: "en", hindi: "hi", auto: "auto" }[language];
    if (!mode) return { status: "error", detail: "unknown language" };
    const before = hooks.getLanguage?.();
    hooks.setLanguage?.(mode);
    remember("set_language", () => hooks.setLanguage?.(before));
    return ok();
  },
  set_font_size({ size }) {
    if (!FONT_SCALE[size]) return { status: "error", detail: "unknown size" };
    const before = view.font;
    view.font = size;
    applyView();
    hooks.saveFontSize?.(size);
    remember("set_font_size", () => { view.font = before; applyView(); hooks.saveFontSize?.(before); });
    return ok();
  },
  // agent control
  undo_last_action() {
    const last = undoStack.pop();
    if (!last) return ok({ nothing: true });
    last.revert();
    return ok({ detail: last.name });
  },
  // Saathi's own controls
  open_panel({ panel }) { hooks.openPage?.(panel === "close" ? "close" : panel); return ok(); },
  new_chat() { (hooks.afterReply || ((f) => f()))(() => hooks.newChat?.()); return ok(); },
  set_mute({ muted }) {
    const before = hooks.getMute?.();
    hooks.setMute?.(!!muted);
    remember("set_mute", () => hooks.setMute?.(before));
    return ok();
  },
  voice_mode({ open }) { hooks.voiceMode?.(!!open); return ok(); },
  set_timer({ seconds, label = "" }) {
    const s = Math.round(Number(seconds));
    if (!(s >= 1 && s <= 6 * 3600)) return { status: "error", detail: "1 second to 6 hours" };
    timers.start(s, String(label || "").slice(0, 40));
    return ok();
  },
  cancel_timer() { return ok({ count: timers.cancelAll() }); },
  // call / message / maps / UPI / calendar (backend/agent/handoff.py asks). The server gets the intent as said;
  // numbers and UPI ids saved on this device stay here and are filled in when the card is drawn.
  async parse_intent({ text, lang }) {
    const r = parse(text, { contacts: { get: () => null, names: contacts.book().names } });
    if (!r || !DEVICE.has(r.action)) return notFound();
    const ready = device.resolve(r);
    let opened = null;
    if (r.action === "app.open") {
      if (ready.platform === "desktop" && !ready.url) return notFound();   // a phone app: Saathi on a PC may open its own
      if (android.inApp) opened = android.openApp({ ...r.params, name: r.target });
    }
    const copied = r.action === "copy" ? !!(await hooks.copyLastReply?.()) : false;
    return ok({ intent: r, reply: device.reply(ready, lang, { copied, opened }) });
  },
};

export const ACTIONS = Object.keys(HANDLERS);

export async function run(name, args) {
  const handler = HANDLERS[name];
  if (!handler) return { status: "error", detail: `unknown action ${name}` };
  try {
    return (await handler(args || {})) || ok();
  } catch (e) {
    return { status: "error", detail: String(e?.message || e).slice(0, 200) };
  }
}
