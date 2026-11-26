// Microphone: hands-free (Silero VAD v5 via @ricky0123/vad-web 0.0.29) and push-to-talk (AudioWorklet).
// Emits on the bus: "speech-start", "speech-end" {audio: Float32Array 16 kHz}, "misfire", "level" (0..1),
// "vad-prob" (0..1), "vad-adapt" (raised threshold or null), "mic-health" {level, text}, "ptt-start", "ptt-end" {audio}.
import { emit, prefs, app } from "../core/state.js";

// The server sets window.SAATHI_ASSETS: /static/vendor/... when scripts/setup/fetch_vendor.py has run, else the CDN.
const ASSETS = window.SAATHI_ASSETS || {};
const VAD_BASE = ASSETS.vad || "https://cdn.jsdelivr.net/npm/@ricky0123/vad-web@0.0.29/dist/";
const ORT_BASE = ASSETS.ort || "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/";
const CONSTRAINTS = { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } };

let vad = null;
let vadReady = null;

// ---- adaptive threshold: in a noisy room Silero's speech probability idles higher, so raise the bar with it
let speaking = false;
let noise = 0;          // running average of the speech probability between utterances
let autoPos = null;     // raised threshold, or null when the user's own setting is fine
let lastAdapt = 0;

const basePos = () => Number(prefs.vad_pos) || 0.5;
export const effectiveThreshold = () => autoPos ?? basePos();

function vadOptions() {
  const pos = effectiveThreshold();
  return {
    positiveSpeechThreshold: pos,
    negativeSpeechThreshold: Math.max(0.05, pos - 0.15),
    redemptionMs: Number(prefs.vad_silence_ms) || 500,   // silence that ends the turn
    minSpeechMs: Number(prefs.vad_min_ms) || 250,        // shorter = misfire (ignored)
    preSpeechPadMs: 300,                                 // keep the start of the first word
  };
}

function adapt(prob) {
  if (speaking || prefs.vad_adaptive === false || typeof prob !== "number") return;
  noise = noise * 0.97 + prob * 0.03;                    // ~1 s memory at 32 ms frames
  const now = performance.now();
  if (now - lastAdapt < 3000) return;
  lastAdapt = now;
  const want = Math.min(0.9, basePos() + Math.max(0, noise - 0.15) * 1.5);
  const next = want - basePos() < 0.04 ? null : Math.round(want * 100) / 100;
  if (next !== autoPos) {
    autoPos = next;
    updateVad();
    emit("vad-adapt", autoPos);
  }
}

// ---- mic health: muted by the system, unplugged, or a low-quality Bluetooth call profile
function watchTrack(stream) {
  const track = stream.getAudioTracks()[0];
  if (!track) return;
  const label = track.label || "";
  if (/hands-?free|\bhfp\b/i.test(label)) {
    emit("mic-health", { level: "info", text: `Using “${label}”. Bluetooth call mode sounds muffled; the built-in mic may work better.` });
  }
  track.onmute = () => emit("mic-health", { level: "warn", text: "The microphone was muted by the system or another app." });
  track.onunmute = () => emit("mic-health", { level: "ok", text: "Microphone is back." });
  track.onended = () => emit("mic-health", { level: "error", text: "The microphone was disconnected. Tap the mic to start again." });
}

async function openMic() {
  const stream = await navigator.mediaDevices.getUserMedia(CONSTRAINTS);
  watchTrack(stream);
  return stream;
}

function rms(frame) {
  let s = 0;
  for (let i = 0; i < frame.length; i++) s += frame[i] * frame[i];
  return Math.min(1, Math.sqrt(s / (frame.length || 1)) * 6);
}

export async function startHandsFree() {
  if (!window.vad) throw new Error("Voice detector failed to load. Check your internet connection and reload the page.");
  if (!vadReady) {
    vadReady = window.vad.MicVAD.new({
      model: "v5",
      baseAssetPath: VAD_BASE,
      onnxWASMBasePath: ORT_BASE,
      startOnLoad: false,
      getStream: openMic,
      resumeStream: openMic,
      ...vadOptions(),
      onSpeechStart: () => { speaking = true; emit("speech-start"); },
      onSpeechEnd: (audio) => { speaking = false; emit("speech-end", { audio }); },
      onVADMisfire: () => { speaking = false; emit("misfire"); },
      onFrameProcessed: (probs, frame) => {
        const p = probs && probs.isSpeech;
        emit("vad-prob", p);
        adapt(p);
        if (frame) emit("level", rms(frame));
      },
    }).then((v) => (vad = v));
  }
  await vadReady;
  await vad.start();
  app.listening = true;
  detectHeadphones();
}

export function pauseHandsFree() {
  if (vad) vad.pause();
  app.listening = false;
  emit("level", 0);
}

export function updateVad() {
  if (prefs.vad_adaptive === false && autoPos !== null) { autoPos = null; emit("vad-adapt", null); }
  if (!vad) return;
  try { vad.setOptions(vadOptions()); } catch (e) { console.warn("VAD setOptions failed", e); }
}

// ------------------------------------------------------------------ push-to-talk
const WORKLET = `class Rec extends AudioWorkletProcessor {
  process(inputs) { const ch = inputs[0] && inputs[0][0]; if (ch) this.port.postMessage(ch.slice(0)); return true; }
}
registerProcessor("rec", Rec);`;

let ptt = null; // {ctx, stream, node, chunks, recording}

async function ensurePtt() {
  if (ptt) return ptt;
  const stream = await openMic();
  const ctx = new AudioContext();
  const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
  await ctx.audioWorklet.addModule(url);
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "rec");
  ptt = { ctx, stream, node, chunks: [], recording: false };
  node.port.onmessage = (e) => {
    if (!ptt.recording) return;
    ptt.chunks.push(e.data);
    emit("level", rms(e.data));
  };
  src.connect(node);
  detectHeadphones();
  return ptt;
}

export async function pttDown() {
  const p = await ensurePtt();
  if (p.ctx.state === "suspended") await p.ctx.resume();
  p.chunks = [];
  p.recording = true;
  emit("ptt-start");
}

export function pttUp() {
  if (!ptt || !ptt.recording) return;
  ptt.recording = false;
  emit("level", 0);
  const n = ptt.chunks.reduce((a, c) => a + c.length, 0);
  const all = new Float32Array(n);
  let o = 0;
  for (const c of ptt.chunks) { all.set(c, o); o += c.length; }
  ptt.chunks = [];
  emit("ptt-end", { audio: resample(all, ptt.ctx.sampleRate, 16000) });
}

export function releasePtt() {
  if (!ptt) return;
  ptt.stream.getTracks().forEach((t) => t.stop());
  ptt.ctx.close();
  ptt = null;
}

function resample(input, from, to) {
  if (from === to) return input;
  const n = Math.round(input.length * to / from);
  const out = new Float32Array(n);
  const r = from / to;
  for (let i = 0; i < n; i++) {
    const x = i * r, i0 = Math.floor(x), i1 = Math.min(i0 + 1, input.length - 1), t = x - i0;
    out[i] = input[i0] * (1 - t) + input[i1] * t;
  }
  return out;
}

// ------------------------------------------------------------------ headphones (for the echo guard)
export async function detectHeadphones() {
  try {
    const devs = await navigator.mediaDevices.enumerateDevices();
    const outs = devs.filter((d) => d.kind === "audiooutput");
    const def = outs.find((d) => d.deviceId === "default") || outs[0];
    app.headphones = /head|ear|bud|airpod|bluetooth|hands-?free|\bbt\b/i.test((def && def.label) || "");
  } catch { app.headphones = false; }
  return app.headphones;
}
if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
  navigator.mediaDevices.addEventListener("devicechange", detectHeadphones);
}
