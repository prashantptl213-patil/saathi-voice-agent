// Notes & Reminders tab.
import { api } from "../core/api.js";
import { $, h, iconBtn } from "../core/dom.js";
import { toast } from "../core/toast.js";
import { copyText, undoable } from "../core/ui.js";
import { remindersChanged } from "../features/android.js";
import { itemActions, renderList } from "./common.js";

let notes = [], reminders = [];
const hidden = { notes: new Set(), reminders: new Set() };   // deleted, but the Undo toast is still up

const fmtDue = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const fmtDay = (iso) => new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });
const REPEAT_LABEL = { daily: "every day", weekdays: "weekdays", weekly: "every week", monthly: "every month" };

// value for <input type="datetime-local">, local time
function localInput(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

function defaultDue() {
  const d = new Date(Date.now() + 60 * 60000);
  d.setMinutes(d.getMinutes() < 30 ? 30 : 60, 0, 0);
  return localInput(d);
}

export async function refreshPersonal() {
  try {
    const [n, r] = await Promise.all([api.notes(), api.reminders()]);
    notes = n.notes;
    reminders = r.reminders;
  } catch { return; }
  remindersChanged();
  // a reminder ringing refreshes this panel; don't wipe an edit in progress
  if (!$("reminderList").querySelector(".item-edit")) renderReminders();
  if (!$("noteList").querySelector(".item-edit")) renderNotes();
}

// ---- reminders
function renderReminders() {
  const list = reminders.filter((x) => !hidden.reminders.has(x.id));
  $("reminderCount").textContent = list.length ? String(list.length) : "";
  renderList($("reminderList"), list, (x) => {
    const li = h("li", { class: "item", dataset: { id: x.id } });
    const main = h("div", { class: "item-main" }, h("p", { class: "item-text", text: x.text }),
      h("small", { class: "due", text: fmtDue(x.due_at) + (x.repeat ? ` · ${REPEAT_LABEL[x.repeat]}` : "") }));
    li.append(main, itemActions(
      iconBtn("edit", `Edit reminder ${x.text}`, () => editReminder(li, x), { class: "icon-btn" }),
      iconBtn("x", `Cancel reminder ${x.text}`, () => cancelReminder(x), { class: "icon-btn" })));
    return li;
  }, "No upcoming reminders.");
}

function editReminder(li, x) {
  const text = h("input", { type: "text", value: x.text, maxlength: 500, "aria-label": "Reminder text" });
  const due = h("input", { type: "datetime-local", value: localInput(new Date(x.due_at)), "aria-label": "When" });
  const rep = h("select", { "aria-label": "Repeat" }, ...[["", "Once"], ["daily", "Daily"], ["weekdays", "Weekdays"],
    ["weekly", "Weekly"], ["monthly", "Monthly"]].map(([v, t]) => h("option", { value: v, text: t, selected: (x.repeat || "") === v || null })));
  const form = h("form", { class: "item-edit" }, text, h("div", { class: "form-row" }, due, rep),
    h("div", { class: "form-row" },
      h("button", { type: "button", class: "btn small", text: "Cancel", onclick: () => renderReminders() }),
      h("button", { type: "submit", class: "btn primary small", text: "Save" })));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      Object.assign(x, await api.editReminder(x.id, { text: text.value.trim(), due_at: due.value, repeat: rep.value }));
      renderReminders();
      toast("Reminder updated", { type: "ok", timeout: 1500 });
    } catch (err) { toast(err.message, { type: "error" }); }
  });
  form.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); renderReminders(); } });
  li.replaceChildren(form);
  text.focus();
}

function cancelReminder(x) {
  undoable({
    message: `Reminder cancelled: “${x.text}”`,
    hide: () => { hidden.reminders.add(x.id); renderReminders(); },
    restore: () => { hidden.reminders.delete(x.id); renderReminders(); },
    commit: async () => { await api.cancelReminder(x.id); hidden.reminders.delete(x.id); reminders = reminders.filter((r) => r.id !== x.id); },
  });
}

// ---- notes
function renderNotes() {
  const q = $("noteSearch").value.trim().toLowerCase();
  const all = notes.filter((x) => !hidden.notes.has(x.id));
  const list = q ? all.filter((x) => x.text.toLowerCase().includes(q)) : all;
  $("noteCount").textContent = all.length ? String(all.length) : "";
  renderList($("noteList"), list, (x) => {
    const li = h("li", { class: x.pinned ? "item pinned" : "item", dataset: { id: x.id } });
    li.append(h("div", { class: "item-main" }, h("p", { class: "item-text", text: x.text }),
      h("small", { text: (x.pinned ? "📌 Pinned · " : "") + fmtDay(x.created_at) })),
    itemActions(
      iconBtn(x.pinned ? "unpin" : "pin", x.pinned ? "Unpin note" : "Pin note", () => togglePin(x), { class: "icon-btn" }),
      iconBtn("copy", "Copy note", () => copyText(x.text, "Note copied"), { class: "icon-btn" }),
      iconBtn("edit", "Edit note", () => editNote(li, x), { class: "icon-btn" }),
      iconBtn("trash", "Delete note", () => deleteNote(x), { class: "icon-btn" })));
    return li;
  }, q ? "No notes match your search." : "No notes yet. Write one above, or say “note karo…”.");
}

async function togglePin(x) {
  try {
    await api.pinNote(x.id, !x.pinned);
    refreshPersonal();   // pinned notes move to the top
  } catch (err) { toast(err.message, { type: "error" }); }
}

function editNote(li, x) {
  const area = h("textarea", { rows: 3, maxlength: 4000, "aria-label": "Edit note" });
  area.value = x.text;
  const save = async () => {
    const text = area.value.trim();
    if (!text) return;
    try {
      x.text = (await api.editNote(x.id, text)).text;
      renderNotes();
      toast("Note saved", { type: "ok", timeout: 1500 });
    } catch (err) { toast(err.message, { type: "error" }); }
  };
  area.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
    if (e.key === "Escape") { e.stopPropagation(); renderNotes(); }
  });
  li.replaceChildren(h("div", { class: "item-edit" }, area, h("div", { class: "form-row" },
    h("button", { type: "button", class: "btn small", text: "Cancel", onclick: () => renderNotes() }),
    h("button", { type: "button", class: "btn primary small", text: "Save", onclick: save }))));
  area.focus();
}

function deleteNote(x) {
  undoable({
    message: "Note deleted",
    hide: () => { hidden.notes.add(x.id); renderNotes(); },
    restore: () => { hidden.notes.delete(x.id); renderNotes(); },
    commit: async () => { await api.deleteNote(x.id); hidden.notes.delete(x.id); notes = notes.filter((n) => n.id !== x.id); },
  });
}

export function bindNotes() {
  $("reminderDue").value = defaultDue();
  $("reminderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("reminderText").value.trim();
    if (!text) return;
    try {
      const r = await api.addReminder(text, $("reminderDue").value, $("reminderRepeat").value);
      if (r) toast(`Reminder set for ${fmtDue(r.due_at)}${r.repeat ? `, ${REPEAT_LABEL[r.repeat]}` : ""}`, { type: "ok" });
      $("reminderRepeat").value = "";
      $("reminderText").value = "";
      $("reminderDue").value = defaultDue();
      refreshPersonal();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
  const addNote = async () => {
    const text = $("noteText").value.trim();
    if (!text) { $("noteText").focus(); return; }
    try { if (await api.addNote(text)) toast("Note saved", { type: "ok", timeout: 1500 }); $("noteText").value = ""; refreshPersonal(); }
    catch (err) { toast(err.message, { type: "error" }); }
  };
  $("noteForm").addEventListener("submit", (e) => { e.preventDefault(); addNote(); });
  $("noteText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); addNote(); } });
  $("noteSearch").addEventListener("input", renderNotes);
}
