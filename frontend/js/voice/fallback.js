// The browser's own voice (speechSynthesis), used when the server's text-to-speech is still loading or failed.
// Sounds plainer than Supertonic, but a spoken reply beats a silent one.
import { prefs } from "../core/state.js";

const synth = window.speechSynthesis;
let queued = 0;

export const available = () => !!synth;
export const speaking = () => queued > 0;

function voiceFor(lang) {
  const want = lang === "hi" ? /^hi/i : /^en-(IN|GB|US)/i;
  return (synth.getVoices() || []).find((v) => want.test(v.lang)) || null;
}

/** Queue one sentence. onStart / onDone let the caller show the "speaking" state. */
export function speak(text, lang, { onStart, onDone } = {}) {
  if (!synth || !text || prefs.mute) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === "hi" ? "hi-IN" : "en-IN";
  const v = voiceFor(lang);
  if (v) u.voice = v;
  u.rate = Math.min(1.4, Math.max(0.7, Number(prefs.speed) || 1));
  u.volume = Math.min(1, prefs.volume ?? 1);
  queued++;
  u.onstart = () => onStart && onStart();
  u.onend = u.onerror = () => { queued = Math.max(0, queued - 1); if (!queued && onDone) onDone(); };
  synth.speak(u);
}

export function stop() {
  if (!synth) return;
  queued = 0;
  synth.cancel();
}
