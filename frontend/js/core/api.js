// REST helpers.
// New notes, reminders, list items and memories made while offline are kept in localStorage and sent when
// the connection comes back (flushQueue). Those calls then resolve to null, so callers must allow for it.
const QUEUE_KEY = "saathi.offline-queue";

function readQueue() { try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]"); } catch { return []; } }
function writeQueue(q) { try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q)); } catch { /* private mode */ } }
export const queuedCount = () => readQueue().length;

async function queueable(method, url, body) {
  try {
    return await req(method, url, body);
  } catch (e) {
    if (navigator.onLine && !(e instanceof TypeError)) throw e;   // a real error from the server
    writeQueue([...readQueue(), { method, url, body, at: Date.now() }]);
    window.dispatchEvent(new CustomEvent("saathi-queued"));
    return null;
  }
}

/** Send what was saved offline, oldest first. Returns how many went through. */
export async function flushQueue() {
  let q = readQueue(), sent = 0;
  while (q.length) {
    try { await req(q[0].method, q[0].url, q[0].body); } catch (e) { if (e instanceof TypeError) break; }   // still offline: try later
    q = q.slice(1);
    writeQueue(q);
    sent++;
  }
  return sent;
}

// Lists and notes: the last copy is kept so the panels (and offline commands) still work without the server.
function cachedGet(url, key) {
  return req("GET", url).then((r) => {
    try { localStorage.setItem(`saathi.cache.${key}`, JSON.stringify(r)); } catch { /* full or private mode */ }
    return r;
  }, (e) => {
    const copy = readCache(key);
    if (e instanceof TypeError && copy) return { ...copy, offline: true };
    throw e;
  });
}
function readCache(key) { try { return JSON.parse(localStorage.getItem(`saathi.cache.${key}`) || "null"); } catch { return null; } }

async function req(method, url, body, isForm = false) {
  const opts = { method, headers: {}, keepalive: method === "DELETE" };  // deletes finish even if the page closes
  if (body !== undefined) {
    if (isForm) opts.body = body;
    else { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  }
  const r = await fetch(url, opts);
  if (r.status === 401) { location.href = "/login"; throw new Error("login required"); }
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
    throw new Error(detail);
  }
  return r.status === 204 ? null : r.json();
}

export const api = {
  health: () => req("GET", "/api/health"),
  config: () => req("GET", "/api/config"),
  models: () => req("GET", "/api/models"),
  conversations: (q = "") => req("GET", `/api/conversations${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  updateConversation: (id, patch) => req("PATCH", `/api/conversations/${id}`, patch),
  deleteConversation: (id) => req("DELETE", `/api/conversations/${id}`),
  messages: (id, before = null, limit = 40) =>
    req("GET", `/api/conversations/${id}/messages?limit=${limit}${before ? `&before=${before}` : ""}`),
  docs: () => req("GET", "/api/docs"),
  uploadDocs: (files) => { const fd = new FormData(); for (const f of files) fd.append("files", f); return req("POST", "/api/docs", fd, true); },
  deleteDoc: (name) => req("DELETE", `/api/docs/${encodeURIComponent(name)}`),
  deleteMessage: (cid, mid) => req("DELETE", `/api/conversations/${cid}/messages/${mid}`),
  exportUrl: (cid) => `/api/conversations/${cid}/export`,
  lists: () => cachedGet("/api/lists", "lists"),
  cachedLists: () => readCache("lists")?.lists || [],
  createList: (name) => req("POST", "/api/lists", { name }),
  deleteList: (id) => req("DELETE", `/api/lists/${id}`),
  addListItem: (id, text) => queueable("POST", `/api/lists/${id}/items`, { text }),
  editListItem: (id, iid, patch) => req("PATCH", `/api/lists/${id}/items/${iid}`, patch),
  deleteListItem: (id, iid) => req("DELETE", `/api/lists/${id}/items/${iid}`),
  clearDone: (id) => req("POST", `/api/lists/${id}/clear-done`),
  memories: () => req("GET", "/api/memories"),
  addMemory: (text) => queueable("POST", "/api/memories", { text }),
  editMemory: (id, text) => req("PATCH", `/api/memories/${id}`, { text }),
  deleteMemory: (id) => req("DELETE", `/api/memories/${id}`),
  pushKey: () => req("GET", "/api/push/key"),
  pushSubscribe: (sub) => req("POST", "/api/push/subscribe", sub),
  pushUnsubscribe: (endpoint) => req("POST", "/api/push/unsubscribe", { endpoint }),
  pushTest: () => req("POST", "/api/push/test"),
  cricket: (q = "") => req("GET", `/api/cricket?q=${encodeURIComponent(q)}`),
  notes: () => cachedGet("/api/notes", "notes"),
  addNote: (text) => queueable("POST", "/api/notes", { text }),
  editNote: (id, text) => req("PATCH", `/api/notes/${id}`, { text }),
  pinNote: (id, pinned) => req("PATCH", `/api/notes/${id}`, { pinned }),
  deleteNote: (id) => req("DELETE", `/api/notes/${id}`),
  reminders: () => cachedGet("/api/reminders", "reminders"),
  addReminder: (text, due_at, repeat = "") => queueable("POST", "/api/reminders", { text, due_at, repeat }),
  editReminder: (id, patch) => req("PATCH", `/api/reminders/${id}`, patch),
  cancelReminder: (id) => req("DELETE", `/api/reminders/${id}`),
  clearAll: (docs = false) => req("DELETE", `/api/data${docs ? "?docs=true" : ""}`),
};
