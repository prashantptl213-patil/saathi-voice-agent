// Conversation sidebar: grouped list (Pinned / Today / Yesterday / Last 7 days / Older), search,
// rename, pin, delete.
import { api } from "./api.js";
import { $, h, icon, iconBtn, debounce } from "./dom.js";
import { app, emit } from "./state.js";
import { toast } from "./toast.js";

let items = [];
let query = "";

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
    onclick: () => emit("open-conversation", c.id) }, c.title);
  if (c.pinned) { const p = h("span", { class: "pin-mark", title: "Pinned" }); p.append(icon("pin")); open.append(p); }
  const actions = h("div", { class: "conv-actions" },
    iconBtn("pin", c.pinned ? "Unpin chat" : "Pin chat", () => setPinned(c, !c.pinned), { class: "icon-btn" }),
    iconBtn("edit", "Rename chat", () => rename(el, c), { class: "icon-btn" }),
    iconBtn("trash", "Delete chat", () => remove(c), { class: "icon-btn" }));
  el.append(open, actions);
  return el;
}

async function setPinned(c, pinned) {
  try { upsert(await api.updateConversation(c.id, { pinned })); await refresh(); } catch (e) { toast("Could not update chat: " + e.message, { type: "error" }); }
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
    if (save && title && title !== c.title) {
      try { upsert(await api.updateConversation(c.id, { title })); emit("conversation-renamed", { id: c.id, title }); return; }
      catch (e) { toast("Rename failed: " + e.message, { type: "error" }); }
    }
    render();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
  input.addEventListener("blur", () => finish(true));
}

async function remove(c) {
  if (!confirm(`Delete “${c.title}”? This cannot be undone.`)) return;
  try {
    await api.deleteConversation(c.id);
    items = items.filter((x) => x.id !== c.id);
    render();
    emit("conversation-deleted", c.id);
  } catch (e) { toast("Delete failed: " + e.message, { type: "error" }); }
}

export function title(id) {
  const c = items.find((x) => x.id === id);
  return c ? c.title : null;
}

export function init() {
  $("convSearch").addEventListener("input", debounce((e) => { query = e.target.value.trim(); refresh(); }, 200));
  refresh();
}
