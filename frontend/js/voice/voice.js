// Full-screen "Voice mode" overlay with an animated orb (mic level while you talk,
// playback level while Saathi speaks).
import { $ } from "../core/dom.js";
import { player } from "./audio.js";
import { app, on } from "../core/state.js";
import { keepAwake, releaseAwake } from "../features/pwa.js";

let raf = 0;
let micLevel = 0;
let lastFocus = null;

const STATE_TEXT = {
  idle: "Tap the mic to talk", listening: "Listening…", waiting: "Say “Hey Saathi”", hearing: "Hearing you…",
  transcribing: "Transcribing…", thinking: "Thinking…", speaking: "Speaking — talk to interrupt",
};

export function isOpen() { return !$("voiceOverlay").hidden; }

export function openVoice() {
  lastFocus = document.activeElement;
  $("voiceOverlay").hidden = false;
  setState(app.ui);
  $("voMic").focus();
  loop();
  keepAwake(true);
}

export function closeVoice() {
  $("voiceOverlay").hidden = true;
  cancelAnimationFrame(raf);
  releaseAwake();
  if (lastFocus && lastFocus.focus) lastFocus.focus();
}

export function setState(state) {
  $("orb").dataset.state = state === "hearing" || state === "listening" ? "listening" : state === "waiting" ? "idle" : state;
  $("voState").textContent = STATE_TEXT[state] || state;
  $("voStop").hidden = state !== "speaking" && state !== "thinking";
}

export function setCaption(html) { $("voCaption").innerHTML = html; }

function loop() {
  cancelAnimationFrame(raf);
  let smooth = 0;
  const tick = () => {
    const target = player.playing ? player.level() : micLevel;
    smooth += (target - smooth) * 0.35;
    $("orb").style.setProperty("--lvl", smooth.toFixed(3));
    raf = requestAnimationFrame(tick);
  };
  tick();
}

export function init({ onMic, onStop }) {
  on("level", (v) => { micLevel = v || 0; });
  $("voMic").addEventListener("click", onMic);
  $("voStop").addEventListener("click", onStop);
  $("voClose").addEventListener("click", closeVoice);
  $("voiceOverlay").addEventListener("keydown", (e) => {
    if (e.key === "Tab") { // simple focus trap
      const f = [...$("voiceOverlay").querySelectorAll("button:not([hidden])")];
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  });
}
