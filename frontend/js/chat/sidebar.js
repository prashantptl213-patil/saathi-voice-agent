// Conversation sidebar: grouped list (Pinned / Today / Yesterday / Last 7 days / Older), search,
// rename, pin, delete.
import { api } from "../core/api.js";
import { $, h, icon, debounce } from "../core/dom.js";
import { app, emit } from "../core/state.js";
import { toast } from "../core/toast.js";
import { moreButton, undoable } from "../core/ui.js";

let items = [];
let query = "";

// "10:42" today, "Yesterday", "Mon", or "24 Nov"
function when(iso) {
  const d = new Date(iso), now = new Date();
  if (Number.isNaN(d.getTime())) return "";
  const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
  if (days <= 0) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 1) return "Yesterday";
  if (days < 7) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

function group(c) {
  if (c.pinned) return "Pinned";
  const d = new Date(c.updated_at), now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff <= 0) return "Today";
  if (diff === 1) return "Yesterday";
  if (diff < 7) return "Last 7 days";
  return "Older";
}

export async function refresh() {
  const box = $("convList");
  if (!items.length) box.innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
  try {
    items = (await api.conversations(query)).conversations;
  } catch (e) {
    box.innerHTML = "";
    box.append(h("div", { class: "sb-empty", text: "Could not load chats." }));
    return;
  }
  render();
}

export function upsert(conv) {
  const i = items.findIndex((c) => c.id === conv.id);
  if (i >= 0) items[i] = conv; else items.unshift(conv);
  render();
}

export function touch(id) {
  const c = items.find((x) => x.id === id);
  if (c) { c.updated_at = new Date().toISOString(); items.sort((a, b) => (b.pinned - a.pinned) || (b.updated_at > a.updated_at ? 1 : -1)); render(); }
}

export function render() {
  const box = $("convList");
  box.innerHTML = "";
  if (!items.length) {
    box.append(h("div", { class: "sb-empty", text: query ? "No chats match." : "No chats yet. Say hello!" }));
    return;
  }
  let last = null;
  for (const c of items) {
    const g = group(c);
    if (g !== last) { box.append(h("div", { class: "conv-group", role: "heading", "aria-level": "3", text: g })); last = g; }
    box.append(row(c));
  }
}

function row(c) {
  const el = h("div", { class: "conv" + (c.id === app.conversationId ? " active" : ""), dataset: { id: c.id } });
  const open = h("button", { type: "button", class: "conv-open", title: c.title, "aria-current": c.id === app.conversationId ? "page" : null,
    onclick: () => emit("open-conversation", c.id) },
  h("span", { class: "conv-title", text: c.title }), h("small", { class: "conv-sub", text: when(c.updated_at) }));
  if (c.pinned) { const p = h("span", { class: "pin-mark", title: "Pinned" }); p.append(icon("pin")); open.append(p); }
  const actions = h("div", { class: "conv-actions" }, moreButton(`Options for ${c.title}`, () => chatMenu(c, el)));
  el.append(open, actions);
  return el;
}

/** Menu items for one chat; also used by the header's chat menu. */
export function chatMenu(c, rowEl = null) {
  return [
    { label: "Rename", icon: "edit", run: () => (rowEl ? rename(rowEl, c) : emit("rename-chat", c)) },
    { label: c.pinned ? "Unpin" : "Pin to top", icon: c.pinned ? "unpin" : "pin", run: () => setPinned(c, !c.pinned) },
    { label: "Export as Markdown", icon: "download", run: () => exportChat(c) },
    "sep",
    { label: "Delete chat", icon: "trash", danger: true, run: () => remove(c) },
  ];
}

export function exportChat(c) {
  const a = h("a", { href: api.exportUrl(c.id), download: "" });
  document.body.append(a);
  a.click();
  a.remove();
}

export function get(id) { return items.find((x) => x.id === id) || null; }

export async function renameTo(c, title) {
  try { upsert(await api.updateConversation(c.id, { title })); emit("conversation-renamed", { id: c.id, title }); }
  catch (e) { toast("Rename failed: " + e.message, { type: "error" }); }
}

async function setPinned(c, pinned) {
  try {
    upsert(await api.updateConversation(c.id, { pinned }));
    await refresh();
    toast(pinned ? "Pinned to the top" : "Unpinned", { type: "ok", timeout: 1500 });
  } catch (e) { toast("Could not update chat: " + e.message, { type: "error" }); }
}

function rename(el, c) {
  const input = h("input", { class: "rename", value: c.title, "aria-label": "Chat title" });
  el.innerHTML = "";
  el.append(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    if (save && title && title !== c.title) { await renameTo(c, title); return; }
    render();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
  input.addEventListener("blur", () => finish(true));
}

function remove(c) {
  const index = items.findIndex((x) => x.id === c.id);
  undoable({
    message: `Deleted “${c.title}”`,
    hide: () => { items = items.filter((x) => x.id !== c.id); render(); emit("conversation-deleted", c.id); },
    restore: () => { if (!items.some((x) => x.id === c.id)) items.splice(Math.max(0, index), 0, c); render(); },
    commit: () => api.deleteConversation(c.id),
  });
}

export function title(id) {
  const c = items.find((x) => x.id === id);
  return c ? c.title : null;
}

export function init() {
  $("convSearch").addEventListener("input", debounce((e) => { query = e.target.value.trim(); refresh(); }, 200));
  refresh();
}
