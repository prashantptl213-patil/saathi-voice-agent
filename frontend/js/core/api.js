// REST helpers.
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
  lists: () => req("GET", "/api/lists"),
  createList: (name) => req("POST", "/api/lists", { name }),
  deleteList: (id) => req("DELETE", `/api/lists/${id}`),
  addListItem: (id, text) => req("POST", `/api/lists/${id}/items`, { text }),
  editListItem: (id, iid, patch) => req("PATCH", `/api/lists/${id}/items/${iid}`, patch),
  deleteListItem: (id, iid) => req("DELETE", `/api/lists/${id}/items/${iid}`),
  clearDone: (id) => req("POST", `/api/lists/${id}/clear-done`),
  memories: () => req("GET", "/api/memories"),
  addMemory: (text) => req("POST", "/api/memories", { text }),
  editMemory: (id, text) => req("PATCH", `/api/memories/${id}`, { text }),
  deleteMemory: (id) => req("DELETE", `/api/memories/${id}`),
  pushKey: () => req("GET", "/api/push/key"),
  pushSubscribe: (sub) => req("POST", "/api/push/subscribe", sub),
  pushUnsubscribe: (endpoint) => req("POST", "/api/push/unsubscribe", { endpoint }),
  pushTest: () => req("POST", "/api/push/test"),
  cricket: (q = "") => req("GET", `/api/cricket?q=${encodeURIComponent(q)}`),
  notes: () => req("GET", "/api/notes"),
  addNote: (text) => req("POST", "/api/notes", { text }),
  editNote: (id, text) => req("PATCH", `/api/notes/${id}`, { text }),
  deleteNote: (id) => req("DELETE", `/api/notes/${id}`),
  reminders: () => req("GET", "/api/reminders"),
  addReminder: (text, due_at, repeat = "") => req("POST", "/api/reminders", { text, due_at, repeat }),
  editReminder: (id, patch) => req("PATCH", `/api/reminders/${id}`, patch),
  cancelReminder: (id) => req("DELETE", `/api/reminders/${id}`),
  clearAll: (docs = false) => req("DELETE", `/api/data${docs ? "?docs=true" : ""}`),
};
