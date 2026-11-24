// Right drawer: Documents, Notes & Reminders, Settings, Latency.
import { api } from "./api.js";
import { $, h, iconBtn } from "./dom.js";
import { app, emit, prefs, savePrefs } from "./state.js";
import { toast } from "./toast.js";
import { listIcon } from "./cards.js";
import * as push from "./push.js";
import { ask, copyText, undoable } from "./ui.js";

let current = "docs";

export function open(tab = current) {
  const d = $("drawer");
  d.hidden = false;
  $("app").classList.add("drawer-open");
  $("drawerBtn").setAttribute("aria-expanded", "true");
  select(tab);
  if (window.matchMedia("(max-width: 767px)").matches) $("scrim").hidden = false;
}

export function close() {
  $("drawer").hidden = true;
  $("app").classList.remove("drawer-open");
  $("drawerBtn").setAttribute("aria-expanded", "false");
  if (!$("app").classList.contains("sb-mobile-open")) $("scrim").hidden = true;
}

export const isOpen = () => !$("drawer").hidden;

export function select(tab) {
  current = tab;
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.tab === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    $(`panel-${t.dataset.tab}`).hidden = !on;
  });
  $("drawerTitle").textContent = { docs: "Documents", personal: "Notes & Reminders", lists: "Lists", settings: "Settings", latency: "Latency" }[tab];
  if (tab === "lists") refreshLists();
  if (tab === "settings") { refreshMemories(); refreshPush(); }
  if (tab === "docs") refreshDocs();
  if (tab === "personal") refreshPersonal();
  if (tab === "latency") renderLatency();
}

// ------------------------------------------------------------------ documents
function renderList(el, items, render, empty) {
  el.innerHTML = "";
  if (!items.length) { el.append(h("li", { class: "empty-li", text: empty })); return; }
  for (const it of items) el.append(render(it));
}

export async function refreshDocs() {
  const ul = $("docList");
  try {
    const r = await api.docs();
    renderList(ul, r.files, (f) => h("li", {},
      h("span", {}, f.name, " ", h("small", { text: `· ${f.chunks} chunks` })),
      iconBtn("trash", `Delete ${f.name}`, async () => {
        const r = await ask({ title: "Remove this document?", body: `“${f.name}” will be removed from your documents and its search index.`,
          confirm: "Remove", danger: true });
        if (!r.ok) return;
        try { await api.deleteDoc(f.name); refreshDocs(); toast(`Removed ${f.name}`, { type: "ok" }); }
        catch (e) { toast("Delete failed: " + e.message, { type: "error" }); }
      }, { class: "icon-btn" })), "No documents yet. Drop a PDF, DOCX or text file above.");
  } catch { renderList(ul, [], null, "Could not load documents"); }
}

export async function upload(files) {
  if (!files || !files.length) return;
  const title = $("dropTitle");
  title.textContent = "Indexing…";
  try {
    const r = await api.uploadDocs(files);
    toast(`Added ${r.added.map((a) => `${a.name} (${a.chunks} chunks)`).join(", ")}`, { type: "ok" });
  } catch (e) {
    toast("Upload failed: " + e.message, { type: "error", timeout: 8000 });
  } finally {
    title.textContent = "Drop files or click to upload";
    refreshDocs();
  }
}

// ------------------------------------------------------------------ notes & reminders
let notes = [], reminders = [];
const hidden = { notes: new Set(), reminders: new Set() };   // deleted, waiting for the Undo window to pass

const fmtDue = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const REPEAT_LABEL = { daily: "every day", weekdays: "weekdays", weekly: "every week", monthly: "every month" };
const fmtDay = (iso) => new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });

/** "2026-11-24T18:30" for <input type=datetime-local>, in local time. */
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
  } catch { return; /* server not ready */ }
  // never throw away an edit in progress (a reminder ringing refreshes this panel)
  if (!$("reminderList").querySelector(".item-edit")) renderReminders();
  if (!$("noteList").querySelector(".item-edit")) renderNotes();
}

function itemActions(...buttons) { return h("div", { class: "item-actions" }, ...buttons); }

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
      renderReminders();   // closes the editor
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

function renderNotes() {
  const q = $("noteSearch").value.trim().toLowerCase();
  const all = notes.filter((x) => !hidden.notes.has(x.id));
  const list = q ? all.filter((x) => x.text.toLowerCase().includes(q)) : all;
  $("noteCount").textContent = all.length ? String(all.length) : "";
  renderList($("noteList"), list, (x) => {
    const li = h("li", { class: "item", dataset: { id: x.id } });
    li.append(h("div", { class: "item-main" }, h("p", { class: "item-text", text: x.text }),
      h("small", { text: fmtDay(x.created_at) })),
    itemActions(
      iconBtn("copy", "Copy note", () => copyText(x.text, "Note copied"), { class: "icon-btn" }),
      iconBtn("edit", "Edit note", () => editNote(li, x), { class: "icon-btn" }),
      iconBtn("trash", "Delete note", () => deleteNote(x), { class: "icon-btn" })));
    return li;
  }, q ? "No notes match your search." : "No notes yet. Write one above, or say “note karo…”.");
}

function editNote(li, x) {
  const area = h("textarea", { rows: 3, maxlength: 4000, "aria-label": "Edit note" });
  area.value = x.text;
  const save = async () => {
    const text = area.value.trim();
    if (!text) return;
    try {
      x.text = (await api.editNote(x.id, text)).text;
      renderNotes();   // closes the editor
      toast("Note saved", { type: "ok", timeout: 1500 });
    }
    catch (err) { toast(err.message, { type: "error" }); }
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

// ------------------------------------------------------------------ lists (shopping, to-do...)
let lists = [];
const hiddenLists = new Set();
const titleCase = (s) => (s || "").replace(/(^|\s)\S/g, (m) => m.toUpperCase());

export async function refreshLists() {
  try { lists = (await api.lists()).lists; } catch { return; }
  renderLists();
}

function replaceList(updated) {
  lists = lists.map((l) => (l.id === updated.id ? updated : l));
  renderLists();
  emit("lists-changed");
}

function renderLists() {
  const box = $("listsBox");
  const shown = lists.filter((l) => !hiddenLists.has(l.id));
  if (!shown.length) { box.replaceChildren(h("p", { class: "hint empty-lists", text: "No lists yet. Create one above, or just say “add milk to my shopping list”." })); return; }
  box.replaceChildren(...shown.map((l) => {
    const open = l.items.filter((i) => !i.done).length, done = l.items.length - open;
    const input = h("input", { type: "text", maxlength: 120, placeholder: "Add an item…", "aria-label": `Add to ${l.name}` });
    const form = h("form", { class: "inline-form" }, input,
      h("button", { type: "submit", class: "btn small", "aria-label": `Add to ${l.name}` }, h("span", { text: "Add" })));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!input.value.trim()) return;
      try { replaceList(await api.addListItem(l.id, input.value.trim())); $("listsBox").querySelector(`[data-list="${l.id}"] .inline-form input`)?.focus(); }
      catch (err) { toast(err.message, { type: "error" }); }
    });
    return h("section", { class: "card-sec list-sec", dataset: { list: l.id } },
      h("div", { class: "sec-head" },
        h("h3", {}, `${listIcon(l.name)} ${titleCase(l.name)}`, h("span", { class: "count", text: open ? String(open) : "" })),
        h("div", { class: "item-actions" },
          done ? h("button", { type: "button", class: "btn small", text: `Clear ${done} done`, onclick: async () => {
            try { replaceList(await api.clearDone(l.id)); } catch (err) { toast(err.message, { type: "error" }); }
          } }) : null,
          iconBtn("trash", `Delete the ${l.name} list`, () => undoable({
            message: `Deleted the ${l.name} list`,
            hide: () => { hiddenLists.add(l.id); renderLists(); },
            restore: () => { hiddenLists.delete(l.id); renderLists(); },
            commit: async () => { await api.deleteList(l.id); hiddenLists.delete(l.id); lists = lists.filter((x) => x.id !== l.id); },
          }), { class: "icon-btn" }))),
      l.items.length ? h("ul", { class: "check-list" }, ...l.items.map((i) => h("li", { class: i.done ? "done" : "" },
        h("label", {}, h("input", { type: "checkbox", checked: i.done || null, onchange: async (e) => {
          try { replaceList(await api.editListItem(l.id, i.id, { done: e.target.checked })); }
          catch (err) { e.target.checked = !e.target.checked; toast(err.message, { type: "error" }); }
        } }), h("span", { text: i.text })),
        iconBtn("x", `Remove ${i.text}`, async () => {
          try { replaceList(await api.deleteListItem(l.id, i.id)); } catch (err) { toast(err.message, { type: "error" }); }
        }, { class: "icon-btn" })))) : h("p", { class: "hint", text: "Empty list." }),
      form);
  }));
}

function bindLists() {
  $("listForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("listName").value.trim();
    if (!name) return;
    try { await api.createList(name); $("listName").value = ""; refreshLists(); }
    catch (err) { toast(err.message, { type: "error" }); }
  });
}

// ------------------------------------------------------------------ memory
let memories = [];

export async function refreshMemories() {
  try { memories = (await api.memories()).memories; } catch { return; }
  renderMemories();
}

function renderMemories() {
  renderList($("memoryList"), memories, (m) => {
    const li = h("li", { class: "item" });
    li.append(h("div", { class: "item-main" }, h("p", { class: "item-text", text: m.text })),
      h("div", { class: "item-actions" },
        iconBtn("edit", "Edit memory", async () => {
          const r = await ask({ title: "Edit memory", confirm: "Save", input: { value: m.text, label: "Memory" } });
          if (!r.ok) return;
          try { await api.editMemory(m.id, r.value); refreshMemories(); } catch (e) { toast(e.message, { type: "error" }); }
        }, { class: "icon-btn" }),
        iconBtn("trash", "Forget this", () => undoable({
          message: "Forgotten",
          hide: () => { memories = memories.filter((x) => x.id !== m.id); renderMemories(); },
          restore: () => refreshMemories(),
          commit: () => api.deleteMemory(m.id),
        }), { class: "icon-btn" })));
    return li;
  }, "Nothing remembered yet.");
}

// ------------------------------------------------------------------ notifications (Web Push)
async function refreshPush() {
  const st = await push.status();
  const btn = $("pushToggle"), test = $("pushTest"), msg = $("pushStatus");
  btn.disabled = !st.supported || !st.serverReady;
  test.hidden = !st.subscribed;
  btn.textContent = st.subscribed ? "Turn off on this device" : "Turn on notifications";
  btn.classList.toggle("primary", !st.subscribed);
  msg.textContent = !st.supported ? st.reason
    : !st.serverReady ? st.reason
    : st.permission === "denied" ? "Notifications are blocked for this site. Allow them in the browser's site settings."
    : st.subscribed ? "On: this device gets reminder notifications when Saathi isn't open."
    : "Get reminders as phone or desktop notifications when Saathi isn't open.";
}

function bindMemoryAndPush() {
  $("memoryForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("memoryText").value.trim();
    if (!text) return;
    try { await api.addMemory(text); $("memoryText").value = ""; toast("I'll remember that", { type: "ok", timeout: 1500 }); refreshMemories(); }
    catch (err) { toast(err.message, { type: "error" }); }
  });
  $("pushToggle").addEventListener("click", async () => {
    $("pushToggle").disabled = true;
    try {
      const st = await push.status();
      if (st.subscribed) { await push.disable(); toast("Notifications off on this device", { type: "ok" }); }
      else { await push.enable(); toast("Notifications on. Try “Send a test”.", { type: "ok" }); }
    } catch (err) { toast(err.message, { type: "error", timeout: 8000 }); }
    refreshPush();
  });
  $("pushTest").addEventListener("click", async () => {
    try { const r = await api.pushTest(); toast(r.sent ? "Test sent: it should appear in a moment" : "Couldn't deliver the test", { type: r.sent ? "ok" : "error" }); }
    catch (err) { toast(err.message, { type: "error" }); }
  });
}

function bindPersonal() {
  $("reminderDue").value = defaultDue();
  $("reminderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("reminderText").value.trim();
    if (!text) return;
    try {
      const r = await api.addReminder(text, $("reminderDue").value, $("reminderRepeat").value);
      toast(`Reminder set for ${fmtDue(r.due_at)}${r.repeat ? `, ${REPEAT_LABEL[r.repeat]}` : ""}`, { type: "ok" });
      $("reminderRepeat").value = "";
      $("reminderText").value = "";
      $("reminderDue").value = defaultDue();
      refreshPersonal();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
  const addNote = async () => {
    const text = $("noteText").value.trim();
    if (!text) { $("noteText").focus(); return; }
    try { await api.addNote(text); $("noteText").value = ""; toast("Note saved", { type: "ok", timeout: 1500 }); refreshPersonal(); }
    catch (err) { toast(err.message, { type: "error" }); }
  };
  $("noteForm").addEventListener("submit", (e) => { e.preventDefault(); addNote(); });
  $("noteText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); addNote(); } });
  $("noteSearch").addEventListener("input", renderNotes);
}

// ------------------------------------------------------------------ settings
function fill(sel, values, value, labels = {}) {
  sel.innerHTML = "";
  for (const v of values) sel.append(h("option", { value: v, text: labels[v] || v }));
  if (value && values.includes(value)) sel.value = value;
}

const STT_LABELS = {
  hybrid: "Hybrid — Parakeet (EN) + Whisper-Hinglish (HI)", parakeet: "Parakeet TDT 0.6B v3 (English only)",
  "hinglish-ct2": "Whisper-Hinglish Swift · CTranslate2", hinglish: "Whisper-Hinglish Swift · transformers (slow)",
  "faster-whisper": "faster-whisper (generic)", "qwen3-asr-onnx": "Qwen3-ASR ONNX (experimental)",
};

export function fillSettings(cfg) {
  if (!cfg) return;
  fill($("voiceEn"), cfg.voices.en || [], prefs.voice_en || cfg.voice_en);
  fill($("voiceHi"), cfg.voices.hi || [], prefs.voice_hi || cfg.voice_hi);
  fill($("sttEngine"), cfg.stt_engines, prefs.stt_engine || cfg.stt_engine, STT_LABELS);
  fill($("thinking"), cfg.thinking_levels, prefs.thinking || "default", { default: `Server default (${cfg.thinking})` });
  syncSettingsForm();
}

export async function loadModels(defaultModel) {
  try {
    const r = await api.models();
    fill($("model"), r.models, prefs.model || r.default || defaultModel);
  } catch { fill($("model"), [defaultModel], defaultModel); }
}

export function syncSettingsForm() {
  $("speed").value = prefs.speed; $("speedVal").textContent = `${Number(prefs.speed).toFixed(2)}×`;
  $("vadPos").value = prefs.vad_pos; $("vadPosVal").textContent = Number(prefs.vad_pos).toFixed(2);
  $("vadSilence").value = prefs.vad_silence_ms; $("vadSilenceVal").textContent = `${prefs.vad_silence_ms} ms`;
  $("vadMin").value = prefs.vad_min_ms; $("vadMinVal").textContent = `${prefs.vad_min_ms} ms`;
  $("bargeIn").checked = prefs.barge_in; $("echoGuard").checked = prefs.echo_guard;
  $("persona").value = prefs.persona || "friendly"; $("memoryOn").checked = prefs.memory !== false;
  $("muteSetting").checked = prefs.mute; $("soundCues").checked = prefs.sound_cues !== false; $("wakeWord").checked = !!prefs.wake_word; $("langModeSetting").value = prefs.lang_mode; $("theme").value = prefs.theme;
}

function bindSettings() {
  const map = [
    ["voiceEn", "voice_en", (v) => v], ["voiceHi", "voice_hi", (v) => v], ["speed", "speed", Number],
    ["vadPos", "vad_pos", Number], ["vadSilence", "vad_silence_ms", Number], ["vadMin", "vad_min_ms", Number],
    ["sttEngine", "stt_engine", (v) => v], ["model", "model", (v) => v], ["thinking", "thinking", (v) => v],
    ["langModeSetting", "lang_mode", (v) => v], ["theme", "theme", (v) => v], ["persona", "persona", (v) => v],
  ];
  for (const [id, key, conv] of map) {
    const el = $(id);
    el.addEventListener(el.type === "range" ? "input" : "change", () => {
      savePrefs({ [key]: conv(el.value) });
      syncSettingsForm();
      emit("settings-changed", key);
    });
  }
  for (const [id, key] of [["bargeIn", "barge_in"], ["echoGuard", "echo_guard"], ["muteSetting", "mute"], ["soundCues", "sound_cues"], ["memoryOn", "memory"], ["wakeWord", "wake_word"]]) {
    $(id).addEventListener("change", (e) => { savePrefs({ [key]: e.target.checked }); emit("settings-changed", key); });
  }
  document.querySelectorAll("[data-preview]").forEach((b) => b.addEventListener("click", () => {
    const lang = b.dataset.preview;
    emit("preview", { lang, voice: $(lang === "hi" ? "voiceHi" : "voiceEn").value });
  }));
  $("clearData").addEventListener("click", async () => {
    const r = await ask({ title: "Clear all data?", body: "This deletes all chats, notes and reminders. It can't be undone.",
      confirm: "Delete everything", danger: true, check: "Also delete my uploaded documents" });
    if (!r.ok) return;
    const docs = r.checked;
    try {
      await api.clearAll(docs);
      try { localStorage.removeItem("saathi.feedback"); sessionStorage.clear(); } catch { /* ignore */ }
      toast("All data cleared", { type: "ok" });
      emit("data-cleared");
    } catch (e) { toast("Could not clear data: " + e.message, { type: "error" }); }
  });
}

// ------------------------------------------------------------------ latency
const turns = [];
const SEG = [
  ["upload", "upload", "#94a3b8"], ["stt", "STT", "#14b8a6"], ["llm", "LLM first token", "#8b5cf6"],
  ["chunk", "first chunk", "#60a5fa"], ["tts", "TTS", "#f0954f"], ["play", "→ playback", "#64748b"],
];

export function recordLatency(entry) {
  turns.unshift(entry);
  if (turns.length > 30) turns.pop();
  if (isOpen() && current === "latency") renderLatency();
}

export function renderLatency() {
  const legend = $("latLegend");
  legend.innerHTML = "";
  for (const [, label, color] of SEG) legend.append(h("span", {}, h("i", { style: `background:${color}` }), label));
  const box = $("latList");
  box.innerHTML = "";
  if (!turns.length) { box.append(h("p", { class: "hint", text: "No turns yet." })); return; }
  const table = h("table", { class: "lat-table" },
    h("thead", {}, h("tr", {}, ...["turn", "stt", "llm", "tts", "e2e"].map((t) => h("th", { scope: "col", text: t })))));
  const tbody = h("tbody");
  for (const t of turns) {
    const m = t.timings || {};
    tbody.append(h("tr", {},
      h("td", { text: `#${t.turn} ${t.engine || ""}` }), h("td", { text: m.stt_done ?? "–" }),
      h("td", { text: m.llm_first_token ?? "–" }), h("td", { text: m.first_tts_done ?? "–" }),
      h("td", { text: t.e2e != null ? Math.round(t.e2e) : "–" })));
  }
  table.append(tbody);
  box.append(table);
  for (const t of turns.slice(0, 8)) {
    const m = t.timings || {};
    const total = t.e2e || m.first_audio_sent || m.turn_done || 1;
    const stt = m.stt_done || 0, llm = m.llm_first_token || stt, chunk = m.first_sentence_ready || llm, tts = m.first_tts_done || chunk;
    const up = t.upload || 0;
    const seg = { upload: up, stt, llm: llm - stt, chunk: chunk - llm, tts: tts - chunk,
      play: t.e2e != null ? Math.max(0, t.e2e - (t.vadSilence || 0) - up - tts) : 0 };
    const bar = h("div", { class: "lat-bar", role: "img", "aria-label": `Turn ${t.turn} latency breakdown` });
    const sum = Object.values(seg).reduce((a, b) => a + Math.max(0, b), 0) || total;
    for (const [k, , color] of SEG) bar.append(h("i", { style: `width:${(Math.max(0, seg[k]) / sum) * 100}%;background:${color}`, title: `${k}: ${Math.round(seg[k])} ms` }));
    box.append(h("div", { class: "hint", text: `#${t.turn} · ${t.text ? t.text.slice(0, 40) : ""}` }), bar);
  }
}

// ------------------------------------------------------------------ init
export function init() {
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => select(t.dataset.tab)));
  $("drawer").querySelector(".tabs").addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const tabs = [...document.querySelectorAll(".tab")];
    const i = tabs.findIndex((t) => t.dataset.tab === current);
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    select(next.dataset.tab);
    next.focus();
  });
  $("drawerClose").addEventListener("click", close);
  $("fileInput").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
  const drop = $("drop");
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("fileInput").click(); } });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); });
  bindSettings();
  bindPersonal();
  bindLists();
  bindMemoryAndPush();
  syncSettingsForm();
  app.drawer = { open, close, select };
}
