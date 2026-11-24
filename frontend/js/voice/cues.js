// Soft sound cues, synthesized with WebAudio (no files): listening starts / stops, a tool finished, a reminder,
// an error. Quiet and short (< 0.25 s) so voice detection never mistakes them for speech. Settings → "Sound cues".
import { prefs } from "../core/state.js";

let ctx = null;

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
  }
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}

// browsers only allow audio after a tap or key press: unlock on the first one
for (const ev of ["pointerdown", "keydown"]) document.addEventListener(ev, () => audio(), { once: true, passive: true });

/** notes: [[frequency Hz, start s, length s]] */
function play(notes, volume = 0.06, type = "sine") {
  const ac = audio();
  if (!ac || ac.state !== "running") return;
  const t0 = ac.currentTime + 0.01;
  for (const [freq, start, len] of notes) {
    const osc = ac.createOscillator(), gain = ac.createGain();
    osc.type = type;
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0, t0 + start);
    gain.gain.linearRampToValueAtTime(volume, t0 + start + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + start + len);
    osc.connect(gain).connect(ac.destination);
    osc.start(t0 + start);
    osc.stop(t0 + start + len + 0.02);
  }
}

const CUES = {
  start: () => play([[660, 0, 0.09], [990, 0.07, 0.12]]),            // listening: rising
  stop: () => play([[880, 0, 0.08], [587, 0.06, 0.12]]),             // got it: falling
  tick: () => play([[1320, 0, 0.06]], 0.035, "triangle"),             // a tool finished
  chime: () => play([[784, 0, 0.18], [1047, 0.12, 0.22], [1319, 0.26, 0.3]], 0.07),   // reminder
  error: () => play([[330, 0, 0.12], [247, 0.1, 0.18]], 0.05, "triangle"),
};

export function cue(name) {
  if (prefs.sound_cues === false || prefs.mute) return;
  try { CUES[name]?.(); } catch { /* never let a sound break the app */ }
}
