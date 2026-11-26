// Settings tab: personality & memory, notifications, voice, listening, model, data.
import { api } from "../core/api.js";
import { $, h, iconBtn } from "../core/dom.js";
import { DEFAULTS, emit, prefs, savePrefs } from "../core/state.js";
import { toast } from "../core/toast.js";
import { ask, undoable } from "../core/ui.js";
import * as push from "../features/push.js";
import { changeServer, inApp } from "../features/android.js";
import { renderList } from "./common.js";

// ---- form fields <-> prefs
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
  $("bargeIn").checked = prefs.barge_in;
  $("echoGuard").checked = prefs.echo_guard;
  $("persona").value = prefs.persona || "friendly";
  $("memoryOn").checked = prefs.memory !== false;
  $("muteSetting").checked = prefs.mute;
  $("soundCues").checked = prefs.sound_cues !== false;
  $("wakeWord").checked = !!prefs.wake_word;
  $("vadAdaptive").checked = prefs.vad_adaptive !== false;
  $("langModeSetting").value = prefs.lang_mode;
  $("theme").value = prefs.theme;
}

// ---- memory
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

// ---- notifications
export async function refreshPush() {
  const st = await push.status();
  const btn = $("pushToggle");
  btn.disabled = !st.supported || !st.serverReady;
  btn.textContent = st.subscribed ? "Turn off on this device" : "Turn on notifications";
  btn.classList.toggle("primary", !st.subscribed);
  $("pushTest").hidden = !st.subscribed;
  $("pushStatus").textContent = !st.supported || !st.serverReady ? st.reason
    : st.permission === "denied" ? "Notifications are blocked for this site. Allow them in the browser's site settings."
    : st.subscribed ? "On: this device gets reminder notifications when Saathi isn't open."
    : "Get reminders as phone or desktop notifications when Saathi isn't open.";
}

function bindMemoryAndPush() {
  $("memoryForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("memoryText").value.trim();
    if (!text) return;
    try { if (await api.addMemory(text)) toast("I'll remember that", { type: "ok", timeout: 1500 }); $("memoryText").value = ""; refreshMemories(); }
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
    try {
      const r = await api.pushTest();
      toast(r.sent ? "Test sent: it should appear in a moment" : "Couldn't deliver the test", { type: r.sent ? "ok" : "error" });
    } catch (err) { toast(err.message, { type: "error" }); }
  });
}

export function bindSettings() {
  const fields = [
    ["voiceEn", "voice_en", String], ["voiceHi", "voice_hi", String], ["speed", "speed", Number],
    ["vadPos", "vad_pos", Number], ["vadSilence", "vad_silence_ms", Number], ["vadMin", "vad_min_ms", Number],
    ["sttEngine", "stt_engine", String], ["model", "model", String], ["thinking", "thinking", String],
    ["langModeSetting", "lang_mode", String], ["theme", "theme", String], ["persona", "persona", String],
  ];
  for (const [id, key, conv] of fields) {
    const el = $(id);
    el.addEventListener(el.type === "range" ? "input" : "change", () => {
      savePrefs({ [key]: conv(el.value) });
      syncSettingsForm();
      emit("settings-changed", key);
    });
  }
  const checks = [["bargeIn", "barge_in"], ["echoGuard", "echo_guard"], ["muteSetting", "mute"], ["soundCues", "sound_cues"],
    ["memoryOn", "memory"], ["wakeWord", "wake_word"], ["vadAdaptive", "vad_adaptive"]];
  for (const [id, key] of checks) {
    $(id).addEventListener("change", (e) => { savePrefs({ [key]: e.target.checked }); emit("settings-changed", key); });
  }
  document.querySelectorAll("[data-preview]").forEach((b) => b.addEventListener("click", () => {
    const lang = b.dataset.preview;
    emit("preview", { lang, voice: $(lang === "hi" ? "voiceHi" : "voiceEn").value });
  }));
  $("resetSettings").addEventListener("click", async () => {
    const r = await ask({ title: "Reset settings?", body: "Voices, speed, listening, personality and display go back to the defaults. Your chats, notes and reminders stay.",
      confirm: "Reset" });
    if (!r.ok) return;
    savePrefs({ ...DEFAULTS });
    location.reload();   // simplest way to apply every setting cleanly
  });
  $("clearData").addEventListener("click", async () => {
    const r = await ask({ title: "Clear all data?", body: "This deletes all chats, notes and reminders. It can't be undone.",
      confirm: "Delete everything", danger: true, check: "Also delete my uploaded documents" });
    if (!r.ok) return;
    try {
      await api.clearAll(r.checked);
      try { localStorage.removeItem("saathi.feedback"); sessionStorage.clear(); } catch { /* private mode */ }
      toast("All data cleared", { type: "ok" });
      emit("data-cleared");
    } catch (e) { toast("Could not clear data: " + e.message, { type: "error" }); }
  });
  bindMemoryAndPush();
  $("appServer").hidden = !inApp;
  $("appServer").addEventListener("click", changeServer);
}
