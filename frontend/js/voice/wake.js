// Wake word ("Hey Saathi"). While asleep, each phrase goes to the server only to check for the name
// (backend/voice/wake.py). After the name or a reply we stay awake for a few seconds for follow-ups.
import { $ } from "../core/dom.js";
import { prefs } from "../core/state.js";

const AWAKE_MS = 8000;
let awakeUntil = 0;
let timer = 0;

export const assistantName = () => $("assistantName").textContent || "Saathi";
export const enabled = () => prefs.wake_word && prefs.mic_mode !== "ptt";
export const asleep = () => enabled() && Date.now() > awakeUntil;

/** Stay awake for `ms`; `onSleep` runs when the window ends (to update the mic button). */
export function wakeUp(ms = AWAKE_MS, onSleep = null) {
  if (!enabled()) return;
  awakeUntil = Date.now() + ms;
  clearTimeout(timer);
  if (onSleep) timer = setTimeout(onSleep, ms + 50);
}

export function sleep() { awakeUntil = 0; clearTimeout(timer); }
