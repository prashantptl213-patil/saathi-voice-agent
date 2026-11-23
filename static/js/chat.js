// Message list: rendering, streaming, smart auto-scroll, lazy loading, chips and actions.
import { $, h, icon, iconBtn, fmtTime, fmtFull, reducedMotion } from "./dom.js";
import { renderMarkdown } from "./markdown.js";
import { emit, getMap, setMapItem } from "./state.js";

const scroller = () => $("messages");
const list = () => $("msgList");
const NEAR = 120;
const FEEDBACK = "saathi.feedback";

export const TOOL_META = {
  get_weather: ["🌦", "Weather"], get_cricket_scores: ["🏏", "Cricket"], web_search: ["🔎", "Web search"],
  read_webpage: ["🌐", "Read page"], search_documents: ["📄", "Documents"], add_note: ["📝", "Note saved"],
  list_notes: ["📝", "Notes"], delete_note: ["📝", "Delete note"], add_reminder: ["⏰", "Reminder"],
  list_reminders: ["⏰", "Reminders"], cancel_reminder: ["⏰", "Cancel reminder"], get_current_datetime: ["🕒", "Time"],
  set_theme: ["🌓", "Theme"], open_panel: ["🗂", "Open panel"], new_chat: ["➕", "New chat"], set_mute: ["🔇", "Voice"],
  voice_mode: ["🎙", "Voice mode"], open_website: ["🌐", "Open website"], open_app: ["🖥", "Open app"],
  write_in_notepad: ["🗒", "Notepad"],
};

// ------------------------------------------------------------------ scrolling
let follow = true;

export function nearBottom() {
  const el = scroller();
  return el.scrollHeight - el.scrollTop - el.clientHeight < NEAR;
}

export function scrollToBottom(smooth = false) {
  const el = scroller();
  el.scrollTo({ top: el.scrollHeight, behavior: smooth && !reducedMotion() ? "smooth" : "auto" });
  follow = true;
  $("newMsgs").hidden = true;
}

/** Call after content changed. Follows only if the user was already near the bottom. */
export function afterChange(wasNear) {
  if (wasNear || follow) scrollToBottom(false);
  else $("newMsgs").hidden = false;
}

export function initScroll(onTop) {
  const el = scroller();
  el.addEventListener("scroll", () => {
    follow = nearBottom();
    if (follow) $("newMsgs").hidden = true;
  }, { passive: true });
  $("newMsgs").addEventListener("click", () => scrollToBottom(true));
  new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) onTop();
  }, { root: el, rootMargin: "200px 0px 0px 0px" }).observe($("topSentinel"));
}

// ------------------------------------------------------------------ rendering
export function clear() {
  list().innerHTML = "";
  updateEmpty();
}

export function updateEmpty() {
  const empty = !list().children.length;
  $("empty").hidden = !empty;
  $("msgInner").hidden = empty;
}

function markLast() {
  list().querySelectorAll(".msg.assistant.last").forEach((m) => m.classList.remove("last"));
  const all = list().querySelectorAll(".msg.assistant");
  if (all.length) all[all.length - 1].classList.add("last");
}

function timeEl(iso) {
  return h("time", { datetime: iso || new Date().toISOString(), title: fmtFull(iso), text: fmtTime(iso) });
}

export function userMessage(m) {
  const meta = m.meta || {};
  const stt = meta.stt || {};
  const raw = m.raw_text || m.text;
  const el = h("article", { class: "msg user", dataset: { id: m.id || "" } },
    h("div", { class: "body" },
      h("div", { class: "bubble", text: raw }),
      h("div", { class: "meta" },
        stt.engine ? h("span", { class: "stt-tag", title: `STT ${stt.engine}, ${stt.stt_ms} ms`, text: `${stt.engine} · ${meta.lang || ""}` }) : null,
        timeEl(m.created_at))));
  return el;
}

export function assistantMessage(m = {}) {
  const meta = m.meta || {};
  const el = h("article", { class: "msg assistant" + (m.text !== undefined ? " done" : ""), dataset: { id: m.id || "" } });
  const body = h("div", { class: "body" });
  const chips = h("div", { class: "chips" });
  const md = h("div", { class: "md" });
  const bubble = h("div", { class: "bubble" }, md, h("span", { class: "cursor", "aria-hidden": "true" }));
  const cites = h("div", { class: "cites" });
  const metaRow = h("div", { class: "meta" });
  body.append(chips, bubble, cites, metaRow);
  el.append(h("div", { class: "avatar", "aria-hidden": "true", text: "S" }), body);
  el._raw = m.text || "";
  if (m.text) md.innerHTML = renderMarkdown(m.text);
  for (const t of meta.tools || []) chips.append(toolChip(t));
  renderCitations(el, meta.citations || []);
  if (meta.interrupted) el.classList.add("interrupted");
  if (m.id || m.text !== undefined) finishMeta(el, m.id, m.created_at, meta.latency, null);
  if (meta.route === "local") markLocal(el, meta.router_ms);
  return el;
}

/** "⚡ local" chip: this reply came from the on-device router (FunctionGemma), not Gemini. */
export function markLocal(el, routerMs) {
  const meta = el.querySelector(".meta");
  if (!meta || meta.querySelector(".local-chip")) return;
  const ms = routerMs != null ? ` (router ${routerMs} ms)` : "";
  meta.prepend(h("span", { class: "local-chip", title: `Answered on this server by FunctionGemma${ms}, without Gemini`, text: "⚡ local" }));
}

function toolChip(t) {
  const [emoji, label] = TOOL_META[t.name] || ["🔧", t.name];
  const status = t.status || (t.ok === false ? "error" : "ok");
  const chip = h("div", { class: `chip ${status}`, dataset: { call: t.call || "" } });
  const btn = h("button", { type: "button", "aria-expanded": "false" },
    h("span", { text: `${emoji} ${label}${t.label ? " · " + t.label : ""}` }), h("span", { class: "st", "aria-hidden": "true" }));
  const detail = h("div", { class: "detail", hidden: true });
  btn.addEventListener("click", () => {
    const open = detail.hidden;
    detail.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  });
  btn.setAttribute("aria-label", `${label} ${status === "running" ? "running" : status === "ok" ? "done" : "failed"}. Show details`);
  chip.append(btn, detail);
  fillDetail(detail, t);
  return chip;
}

function fillDetail(detail, t) {
  detail.innerHTML = "";
  detail.append(h("div", {}, h("code", { text: JSON.stringify(t.args || {}) })));
  if (t.summary) detail.append(h("div", { text: t.summary }));
}

export function addTool(el, t) {
  const chips = el.querySelector(".chips");
  const ex = chips.querySelector(`.chip[data-call="${t.call}"]`);
  const chip = toolChip(t);
  if (ex) ex.replaceWith(chip); else chips.append(chip);
}

export function renderCitations(el, citations) {
  const box = el.querySelector(".cites");
  box.innerHTML = "";
  const seen = new Set();
  for (const c of citations || []) {
    if (!c || seen.has(c.label)) continue;
    seen.add(c.label);
    const node = c.url
      ? h("a", { class: "cite", href: c.url, target: "_blank", rel: "noopener noreferrer", text: `🔗 ${c.label}` })
      : h("span", { class: "cite", title: c.heading || "", text: `📄 ${c.label}` });
    box.append(node);
  }
}

// streaming text: re-render markdown at most once per frame
export function appendDelta(el, text) {
  el._raw = (el._raw || "") + text;
  if (el._raf) return;
  el._raf = requestAnimationFrame(() => {
    el._raf = 0;
    const wasNear = nearBottom();
    el.querySelector(".md").innerHTML = renderMarkdown(el._raw);
    afterChange(wasNear);
  });
}

export function finishMeta(el, id, createdAt, latency, e2e) {
  el.classList.add("done");
  if (id) el.dataset.id = id;
  const meta = el.querySelector(".meta");
  meta.innerHTML = "";
  const actions = h("div", { class: "actions" });
  actions.append(
    iconBtn("copy", "Copy message", () => { navigator.clipboard.writeText(el._raw || ""); emit("toast", { msg: "Copied", type: "ok", timeout: 1500 }); }),
    iconBtn("play", "Replay audio", () => emit("replay", el)),
    iconBtn("redo", "Regenerate reply", () => emit("regenerate", el), { class: "regen" }),
  );
  const fb = getMap(FEEDBACK)[id];
  const up = iconBtn("up-thumb", "Good reply", () => vote("up"), { "aria-pressed": String(fb === "up") });
  const down = iconBtn("down-thumb", "Bad reply", () => vote("down"), { "aria-pressed": String(fb === "down") });
  function vote(v) {
    const cur = getMap(FEEDBACK)[el.dataset.id];
    const next = cur === v ? null : v;
    setMapItem(FEEDBACK, el.dataset.id, next);
    up.setAttribute("aria-pressed", String(next === "up"));
    down.setAttribute("aria-pressed", String(next === "down"));
  }
  actions.append(up, down);
  meta.append(timeEl(createdAt), actions);
  if (latency && Object.keys(latency).length) meta.append(latencyDetails(latency, e2e));
  markLast();
}

export function latencyDetails(t, e2e) {
  const first = e2e ?? t.first_audio_sent ?? t.first_tts_done;
  const d = h("details", { class: "lat" });
  d.append(h("summary", { text: `⏱ ${first != null ? (first / 1000).toFixed(2) + " s" : "–"}${e2e != null ? " to first audio" : " server"}` }));
  const g = h("div", { class: "stages" });
  const rows = [["stt_done", "STT"], ["router_done", "router"], ["llm_first_token", "LLM first token"], ["first_tool", "first tool"],
    ["first_sentence_ready", "first chunk"], ["first_tts_done", "first TTS"], ["first_audio_sent", "audio sent"], ["turn_done", "turn done"]];
  for (const [k, label] of rows) if (t[k] != null) g.append(h("span", { text: label }), h("span", { text: `${t[k]} ms` }));
  if (e2e != null) g.append(h("span", { text: "e2e (you → audio)" }), h("span", { text: `${Math.round(e2e)} ms` }));
  d.append(g);
  return d;
}

export function systemLine(text, kind = "") {
  const wasNear = nearBottom();
  const el = h("div", { class: `sys ${kind}`, role: kind === "error" ? "alert" : null, text });
  list().append(el);
  updateEmpty();
  afterChange(wasNear);
  return el;
}

export function append(el) {
  const wasNear = nearBottom();
  list().append(el);
  updateEmpty();
  markLast();
  afterChange(wasNear);
  return el;
}

export function renderHistory(messages, { prepend = false } = {}) {
  const frag = document.createDocumentFragment();
  for (const m of messages) frag.append(m.role === "user" ? userMessage(m) : assistantMessage(m));
  if (prepend) {
    const el = scroller();
    const before = el.scrollHeight;
    list().prepend(frag);
    el.scrollTop += el.scrollHeight - before;  // keep the viewport where it was
  } else {
    list().append(frag);
  }
  updateEmpty();
  markLast();
}

export function lastAssistant() {
  const all = list().querySelectorAll(".msg.assistant");
  return all.length ? all[all.length - 1] : null;
}

export function oldestId() {
  const first = list().querySelector(".msg[data-id]:not([data-id=''])");
  return first ? Number(first.dataset.id) : null;
}

export { icon };
