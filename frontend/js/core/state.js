// Shared state, persisted preferences and a tiny event bus.
const KEY = "saathi.prefs";

export const DEFAULTS = {
  theme: "system",            // system | light | dark
  voice_en: "", voice_hi: "", speed: 1.05,
  lang_mode: "auto",          // auto | en | hi
  mute: false,
  mic_mode: "handsfree",      // handsfree | ptt
  vad_pos: 0.5,               // positiveSpeechThreshold
  vad_silence_ms: 500,        // redemptionMs: silence that ends a turn
  vad_min_ms: 250,            // minSpeechMs: ignore shorter blips
  vad_adaptive: true,         // raise the threshold in a noisy room (voice/mic.js)
  barge_in: true,
  echo_guard: true,
  stt_engine: "",             // "" = server default
  model: "", thinking: "default",
  sidebar_collapsed: false,
  persona: "friendly",        // friendly | professional | funny | didi | teacher (backend/agent/llm.py PERSONAS)
  memory: true,               // use remembered facts in replies
  sound_cues: true,           // soft tones: listening, got it, tool done, reminder
  wake_word: false,           // hands-free only answers after "Hey Saathi" (backend/voice/wake.py)
  volume: 1,                  // reply volume (voice: "louder" / "awaaz kam karo")
  font_size: "medium",         // small | medium | large (voice: "make the text bigger")
};

function load() {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
}

export const prefs = load();

export function savePrefs(patch = {}) {
  Object.assign(prefs, patch);
  try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* private mode */ }
  emit("prefs", prefs);
}

// runtime state (not persisted)
export const app = {
  connected: false,
  conversationId: null,
  activeTurn: 0,       // newest server turn we accept
  dropBelow: 0,        // frames/messages for older turns are stale
  generating: false,   // a turn is in flight on the server
  ui: "idle",          // idle | listening | hearing | transcribing | thinking | speaking
  listening: false,    // mic is on (hands-free) / ptt armed
  config: null,
  headphones: false,
  translate: null,     // translate mode target: "auto" | "en" | "hi", null = off (server-side session state)
};

const bus = new EventTarget();
export function on(name, fn) { bus.addEventListener(name, (e) => fn(e.detail)); }
export function emit(name, detail) { bus.dispatchEvent(new CustomEvent(name, { detail })); }

// small persistent maps (feedback, scroll positions)
export function getMap(key) { try { return JSON.parse(localStorage.getItem(key) || "{}"); } catch { return {}; } }
export function setMapItem(key, k, v) {
  const m = getMap(key);
  if (v === null || v === undefined) delete m[k]; else m[k] = v;
  try { localStorage.setItem(key, JSON.stringify(m)); } catch { /* ignore */ }
}
