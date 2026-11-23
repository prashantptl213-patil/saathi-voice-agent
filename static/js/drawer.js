// Right drawer: Documents, Notes & Reminders, Settings, Latency.
import { api } from "./api.js";
import { $, h, iconBtn } from "./dom.js";
import { app, emit, prefs, savePrefs } from "./state.js";
import { toast } from "./toast.js";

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
  $("drawerTitle").textContent = { docs: "Documents", personal: "Notes & Reminders", settings: "Settings", latency: "Latency" }[tab];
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
        if (!confirm(`Remove “${f.name}” from your documents?`)) return;
        try { await api.deleteDoc(f.name); refreshDocs(); } catch (e) { toast("Delete failed: " + e.message, { type: "error" }); }
      }, { class: "icon-btn" })), "No documents yet");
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
export async function refreshPersonal() {
  try {
    const [n, r] = await Promise.all([api.notes(), api.reminders()]);
    renderList($("reminderList"), r.reminders, (x) => h("li", {},
      h("span", {}, x.text, h("br"), h("small", { text: new Date(x.due_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) })),
      iconBtn("x", `Cancel reminder ${x.text}`, async () => { await api.cancelReminder(x.id); refreshPersonal(); }, { class: "icon-btn" })),
    "No reminders");
    renderList($("noteList"), n.notes, (x) => h("li", {},
      h("span", {}, x.text, h("br"), h("small", { text: new Date(x.created_at).toLocaleDateString() })),
      iconBtn("trash", "Delete note", async () => { await api.deleteNote(x.id); refreshPersonal(); }, { class: "icon-btn" })),
    "No notes");
  } catch { /* server not ready */ }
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
  $("muteSetting").checked = prefs.mute; $("langModeSetting").value = prefs.lang_mode; $("theme").value = prefs.theme;
}

function bindSettings() {
  const map = [
    ["voiceEn", "voice_en", (v) => v], ["voiceHi", "voice_hi", (v) => v], ["speed", "speed", Number],
    ["vadPos", "vad_pos", Number], ["vadSilence", "vad_silence_ms", Number], ["vadMin", "vad_min_ms", Number],
    ["sttEngine", "stt_engine", (v) => v], ["model", "model", (v) => v], ["thinking", "thinking", (v) => v],
    ["langModeSetting", "lang_mode", (v) => v], ["theme", "theme", (v) => v],
  ];
  for (const [id, key, conv] of map) {
    const el = $(id);
    el.addEventListener(el.type === "range" ? "input" : "change", () => {
      savePrefs({ [key]: conv(el.value) });
      syncSettingsForm();
      emit("settings-changed", key);
    });
  }
  for (const [id, key] of [["bargeIn", "barge_in"], ["echoGuard", "echo_guard"], ["muteSetting", "mute"]]) {
    $(id).addEventListener("change", (e) => { savePrefs({ [key]: e.target.checked }); emit("settings-changed", key); });
  }
  document.querySelectorAll("[data-preview]").forEach((b) => b.addEventListener("click", () => {
    const lang = b.dataset.preview;
    emit("preview", { lang, voice: $(lang === "hi" ? "voiceHi" : "voiceEn").value });
  }));
  $("clearData").addEventListener("click", async () => {
    if (!confirm("Delete ALL chats, notes and reminders? Documents are kept. This cannot be undone.")) return;
    const docs = confirm("Also delete all uploaded documents?");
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
  syncSettingsForm();
  app.drawer = { open, close, select };
}
