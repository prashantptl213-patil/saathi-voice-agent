// Saathi front-end entry: WebSocket protocol, turn/state machine, voice controls, wiring.
import { api, flushQueue, queuedCount } from "./core/api.js";
import { KIND, parseFrame, player } from "./voice/audio.js";
import * as chat from "./chat/chat.js";
import { cue } from "./voice/cues.js";
import { $, h, debounce, escapeHtml, setIcon } from "./core/dom.js";
import * as actions from "./actions/executor.js";
import * as drawer from "./panels/drawer.js";
import * as mic from "./voice/mic.js";
import * as pwa from "./features/pwa.js";
import * as sidebar from "./chat/sidebar.js";
import { app, emit, on, prefs, savePrefs } from "./core/state.js";
import * as timers from "./features/timers.js";
import { toast } from "./core/toast.js";
import { ask, closeMenu, copyText, menu } from "./core/ui.js";
import * as voice from "./voice/voice.js";
import * as wake from "./voice/wake.js";
import * as contacts from "./actions/contacts.js";
import * as device from "./actions/device.js";
import * as intents from "./actions/intents.js";
import { copyText as copyToClipboard } from "./features/share.js";
import * as translate from "./features/translate.js";
import { applyTheme, isDark } from "./features/theme.js";
import { hideBanner, showBanner, showLoad } from "./core/banner.js";

const SUGGESTIONS = [
  [new Date().getHours() < 12 ? "Good morning! Brief me" : "What's my day like?", "Your day · weather, reminders, lists", "☀️", "sun"],
  ["Kal Bangalore ka mausam?", "Weather · Hinglish", "🌦", "sky"],
  ["Add bread and eggs to my shopping list", "Lists", "🛒", "leaf"],
  ["5 minute ka timer lagao", "Timer · Hinglish", "⏱", "ink"],
  ["Live India score", "Cricket", "🏏", "grass"],
  ["आज की बड़ी खबरें क्या हैं?", "News · हिंदी", "📰", "rose"],
];
const micBtn = $("micBtn"), input = $("input"), sendBtn = $("sendBtn");

// ====================================================================== websocket
let ws = null, retries = 0, retryTimer = null;
// Idle auto-disconnect (IDLE_DISCONNECT_MIN on the server): on Cloud Run an open WebSocket is billed the whole
// time, so after N idle minutes we close it and wait for the user to come back. Any click or key reconnects.
let paused = false, lastActive = Date.now();
function markActive() {
  lastActive = Date.now();
  if (paused) resume();
}
function resume() {
  paused = false;
  lastActive = Date.now();
  hideBanner("reconnect");
  connect();
}
setInterval(() => {
  const min = app.config?.idle_disconnect_min || 0;
  if (!min || paused || !ws || ws.readyState !== 1 || app.generating) return;
  if (Date.now() - lastActive > min * 60000) {
    paused = true;
    ws.close(4000, "idle");
  }
}, 30000);
for (const ev of ["pointerdown", "keydown", "touchstart"]) document.addEventListener(ev, markActive, { passive: true });

function connect() {
  clearTimeout(retryTimer);
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  ws.onopen = () => {
    app.connected = true;
    retries = 0;
    $("connDot").className = "dot on";
    $("connText").textContent = "Connected";
    statusPill();
    hideBanner("reconnect");
  };
  ws.onclose = (e) => {
    if (e.code === 4401) { location.href = "/login"; return; }  // session expired / logged out
    if (paused) {
      app.connected = false;
      app.generating = false;
      $("connDot").className = "dot wait";
      $("connText").textContent = "Paused";
      statusPill();
      showBanner("reconnect", `Paused after ${app.config?.idle_disconnect_min} idle minutes to save server cost. Reminders won't ring while paused.`,
        "warn", { label: "Reconnect", run: resume });
      setUi(restState());
      return;
    }
    const was = app.connected;
    app.connected = false;
    app.generating = false;
    $("connDot").className = "dot wait";
    $("connText").textContent = "Reconnecting…";
    statusPill();
    // exponential backoff with jitter, so many tabs don't all retry at the same moment
    const delay = Math.round(Math.min(10000, 1000 * 2 ** retries++) * (0.7 + Math.random() * 0.6));
    showBanner("reconnect", `Connection lost — reconnecting in ${Math.round(delay / 1000)} s…`, "warn",
      { label: "Retry now", run: connect });
    if (was) setUi(restState());
    retryTimer = setTimeout(connect, delay);
  };
  ws.onmessage = (e) => {
    if (e.data instanceof ArrayBuffer) onAudio(parseFrame(e.data));
    else onMessage(JSON.parse(e.data));
  };
}

function send(obj) {
  if (ws && ws.readyState === 1) { ws.send(JSON.stringify(obj)); return true; }
  return false;
}

function sendSettings() {
  send({ type: "settings", voice_en: prefs.voice_en, voice_hi: prefs.voice_hi, speed: prefs.speed,
    lang_mode: prefs.lang_mode, mute: prefs.mute, stt_engine: prefs.stt_engine || undefined,
    model: prefs.model || undefined, thinking: prefs.thinking || "default", persona: prefs.persona, memory: prefs.memory !== false });
}

// ====================================================================== turn bookkeeping
const turnEl = {};          // turn -> assistant <article>
const turnAudio = {};       // turn -> [{pcm, sr}] for replay
const msgAudio = {};        // message id -> chunks
const turnInfo = {};        // turn -> {start, upload, firstAudio, engine, text}
let pendingStart = null;    // performance.now() when we sent audio/text (no turn id yet)
let pendingVoice = false;   // that pending turn was spoken (e2e then includes the VAD silence wait)
let pendingBarge = null;    // echo guard: speech during playback not yet confirmed
let ignoreSpeech = false;
let textPending = false;

/** Accept a message for `turn` unless it is stale. `claim` = this message starts the turn we just
 *  sent (transcribing / transcript), so it takes over the pending start time for latency. */
function accept(turn, claim = false) {
  if (turn === undefined || turn === null) return true;
  if (turn < app.dropBelow) return false;
  if (turn > app.activeTurn) app.activeTurn = turn;
  if (claim && pendingStart !== null && turn === app.activeTurn && !(turnInfo[turn] && turnInfo[turn].start)) {
    turnInfo[turn] = { ...(turnInfo[turn] || {}), start: pendingStart, voice: pendingVoice };
    pendingStart = null;
    pendingVoice = false;
  }
  return true;
}

function info(turn) { return (turnInfo[turn] = turnInfo[turn] || {}); }

function onMessage(m) {
  switch (m.type) {
    case "hello": {
      $("assistantName").textContent = m.assistant;
      $("avatarLetter").textContent = (m.assistant || "S")[0];
      setModelBadge(m.model);
      sendSettings();
      send({ type: "bind", conversation_id: app.conversationId });
      syncOffline();
      if (app.translate) send({ type: "translate", target: app.translate });   // a reconnect starts a fresh session
      showLoad(m.load);
      break;
    }
    case "bound":
      app.activeTurn = m.turn;
      app.dropBelow = m.turn + 1;
      break;
    case "status":
      if (!accept(m.turn, m.state === "transcribing")) return;
      if (m.state === "transcribing") { info(m.turn).upload = performance.now(); setUi("transcribing"); cue("stop"); }
      else if (m.state === "thinking") setUi("thinking");
      else if (m.state === "idle") {
        app.generating = false;
        textPending = false;
        updateSend();
        if (!player.playing) setUi(restState());
        if (m.note) caption(`<b>Didn’t catch that</b> — please try again`);
      }
      break;
    case "wake":   // just "Hey Saathi": listen for the request
      if (!accept(m.turn)) return;
      wakeUp();
      cue("start");
      setUi("listening");
      caption(`Yes? <b>I'm listening…</b>`);
      break;
    case "wake_miss":   // not addressed to Saathi: ignored, nothing saved
      if (!player.playing && !app.generating) setUi(restState());
      break;
    case "mode":
      app.translate = m.translate || null;
      translate.render();
      break;
    case "stt_rejected":
      if (!accept(m.turn, true)) return;
      caption(`<b>Didn’t catch that</b>${m.raw ? ` (“${escapeHtml(m.raw)}”)` : ""} — please try again`);
      break;
    case "transcript": {
      if (!accept(m.turn, true)) return;
      app.generating = true;
      textPending = false;
      info(m.turn).engine = m.stt && m.stt.engine;
      wakeUp(60000);   // a turn is under way: no wake word needed until it is over (+ a short follow-up window)
      info(m.turn).text = m.text;
      if (!m.regenerate) chat.append(chat.userMessage({ id: m.message_id, text: m.normalized, raw_text: m.text,
        meta: { lang: m.lang, stt: m.stt }, created_at: new Date().toISOString() }));
      chat.clearFollowups();
      turnEl[m.turn] = chat.append(chat.assistantMessage());
      chat.setStatus(turnEl[m.turn], "Thinking");
      lastSaid = m.text;
      caption(lastSaidHtml());
      if (m.conversation_id) sidebar.touch(m.conversation_id);
      updateSend();
      break;
    }
    case "assistant_delta":
      if (m.turn !== app.activeTurn || !turnEl[m.turn]) return;
      chat.appendDelta(turnEl[m.turn], m.text);
      break;
    case "tool":
    case "tool_result":
      if (m.turn !== app.activeTurn || !turnEl[m.turn]) return;
      chat.addTool(turnEl[m.turn], m);
      if (m.type === "tool") chat.setStatus(turnEl[m.turn], chat.toolStatus(m.name, m.args));
      if (m.type === "tool_result" && m.status === "ok") cue("tick");
      if (m.type === "tool") caption(`Using <b>${escapeHtml((chat.TOOL_META[m.name] || ["", m.name])[1])}</b>…`);
      if (m.type === "tool_result" && /note|reminder/.test(m.name)) drawer.refreshPersonal();
      if (m.type === "tool_result" && /list|check_off/.test(m.name)) drawer.refreshLists();
      if (m.type === "tool_result" && /remember|forget/.test(m.name)) drawer.refreshMemories();
      if (m.citations && m.citations.length) chat.renderCitations(turnEl[m.turn], m.citations);
      break;
    case "speak":
      if (m.turn === app.activeTurn) pendingCaption[m.seq] = m.text;
      break;
    case "speak_text":   // Saathi's voice (our TTS) isn't ready: show the words instead of speaking them
      if (m.turn !== app.activeTurn) return;
      caption(escapeHtml(m.text));
      break;
    case "command":   // instant voice control: "ruko", "repeat that", "louder", "dheere bolo"...
      if (!accept(m.turn, true)) return;
      app.generating = false;
      textPending = false;
      updateSend();
      runCommand(m);
      break;
    case "followups":
      if (m.turn === app.activeTurn && turnEl[m.turn]) chat.setFollowups(turnEl[m.turn], m.items);
      break;
    case "ui_action":
      // a voice action (backend/actions): run it and, if the server waits for it, report how it went
      if (m.id) actions.run(m.name, m.args).then((res) => send({ type: "action_result", id: m.id, ...res }));
      else if (m.turn === app.activeTurn) actions.run(m.name, m.args);
      break;
    case "assistant_done": {
      if (!accept(m.turn)) return;
      const el = turnEl[m.turn];
      const ti = info(m.turn);
      const e2e = ti.firstAudio && ti.start ? ti.firstAudio - ti.start : null;
      if (el) {
        if (m.citations && m.citations.length) chat.renderCitations(el, m.citations);
        chat.finishMeta(el, m.message_id, new Date().toISOString(), m.timings,
          e2e != null && ti.voice ? e2e + prefs.vad_silence_ms : e2e);
        if (m.route === "local") chat.markLocal(el, m.router_ms);
        if (m.message_id && turnAudio[m.turn]) msgAudio[m.message_id] = turnAudio[m.turn];
      }
      app.generating = false;
      updateSend();
      if (m.model) setModelBadge(m.model);
      if (!player.playing) { wakeUp(); setUi(restState()); }   // muted or text-only: the follow-up window starts now
      const entry = { turn: m.turn, timings: m.timings, engine: ti.engine, text: ti.text,
        e2e: e2e != null ? e2e + (ti.voice ? prefs.vad_silence_ms : 0) : null,
        upload: ti.upload && ti.start ? ti.upload - ti.start : 0, vadSilence: ti.voice ? prefs.vad_silence_ms : 0 };
      drawer.recordLatency(entry);
      send({ type: "latency", turn: m.turn, e2e_ms: e2e != null ? Math.round(e2e) : null,
        upload_ms: entry.upload ? Math.round(entry.upload) : null, vad_silence_ms: ti.voice ? prefs.vad_silence_ms : 0 });
      break;
    }
    case "conversation_created":
      app.conversationId = m.conversation.id;
      setHash(m.conversation.id);
      sidebar.upsert(m.conversation);
      setChatTitle(m.conversation.title);
      break;
    case "conversation_updated":
      sidebar.upsert(m.conversation);
      if (m.conversation.id === app.conversationId) setChatTitle(m.conversation.title);
      break;
    case "reminder":
      cue("chime");
      toast(`⏰ ${m.text}`, { type: "reminder", timeout: 30000, action: { label: "Snooze 10 min", run: () => snooze(m.text) } });
      drawer.refreshPersonal();
      break;
    case "model_fallback":
      if ($("modelBadge").textContent !== m.model) toast(`Main model is busy or out of quota — using ${m.model} for now.`, { type: "warn" });
      setModelBadge(m.model);
      break;
    case "error":
      cue("error");
      if (m.code === "quota") toast("Gemini free-tier quota exceeded (main and fallback model). Try again in a minute.", { type: "error", timeout: 10000 });
      else toast(m.text || "Something went wrong", { type: "error", timeout: 8000 });
      if (/can't be edited/.test(m.text || "") && app.conversationId) openConversation(app.conversationId, true);
      textPending = false;
      updateSend();
      break;
    case "notice":
      if (m.stt) toast(m.stt, { type: "info" });
      break;
  }
}

// ====================================================================== audio frames
const pendingCaption = {};

function onAudio(f) {
  if (f.kind === KIND.REPLY || f.kind === KIND.FILLER) {
    if (f.turn !== app.activeTurn || f.turn < app.dropBelow || prefs.mute) return; // stale or muted
    const at = player.play(f.pcm, f.sr);
    const ti = info(f.turn);
    if (f.kind === KIND.REPLY) {
      if (!ti.firstAudio) ti.firstAudio = at;
      (turnAudio[f.turn] = turnAudio[f.turn] || []).push({ pcm: f.pcm, sr: f.sr });
      const text = pendingCaption[f.seq];
      if (text) setTimeout(() => { if (app.ui === "speaking" || player.playing) caption(escapeHtml(text)); }, Math.max(0, at - performance.now()));
    } else if (!ti.firstAudio) ti.firstAudio = at;  // filler counts as "first audio" for e2e
    return;
  }
  if (prefs.mute && f.kind === KIND.REMINDER) return;
  player.play(f.pcm, f.sr); // reminder / preview / replay
}

player.onStart = () => setUi("speaking");
player.onIdle = () => { if (!app.generating) { wakeUp(); setUi(restState()); } else setUi("thinking"); };

// ====================================================================== UI state
const MIC_LABEL = {
  idle: "Start listening", listening: "Stop listening", waiting: "Waiting for the wake word — click to stop listening", hearing: "Listening to you", transcribing: "Transcribing",
  thinking: "Thinking", speaking: "Speaking — talk or press Esc to interrupt",
};

function restState() { return app.listening ? (wake.asleep() ? "waiting" : "listening") : "idle"; }

// stay awake for follow-ups; the mic button goes back to "waiting" when the window ends
function wakeUp(ms) { wake.wakeUp(ms, () => { if (app.ui === "listening") setUi(restState()); }); }

function setUi(s) {
  const prev = app.ui;
  app.ui = s;
  if ((s === "listening" || s === "waiting") && prev === "idle") cue("start");
  // the reply being spoken gets a live "speaking" animation on its avatar
  $("msgList").querySelectorAll(".msg.speaking").forEach((m) => m.classList.remove("speaking"));
  if (s === "speaking" && turnEl[app.activeTurn]) turnEl[app.activeTurn].classList.add("speaking");
  micBtn.dataset.state = s;
  micBtn.setAttribute("aria-label", prefs.mic_mode === "ptt" ? "Hold to talk" : MIC_LABEL[s]);
  voice.setState(s);
  if (voice.isOpen()) pwa.keepAwake(s !== "idle");   // screen stays on while voice mode is busy
  // the pill says what Saathi is doing; the caption next to it shows the last thing you said
  if (s === "listening") caption(prefs.mic_mode === "ptt" ? "Hold the mic or <kbd>Space</kbd> to talk" : lastSaidHtml() || "just speak");
  else if (s === "waiting") caption(`Say “<b>Hey ${escapeHtml(wake.assistantName())}</b>” to talk`);
  else if (s === "hearing" || s === "transcribing") caption(lastSaidHtml());
  else if (s === "idle" && !$("caption").innerHTML.includes("catch")) caption(lastSaidHtml());
  statusPill();
  updateSend();
}

// ---- status pill under the conversation: "● Ready | “last thing you said”"
const PILL = { idle: "Ready", listening: "Listening", waiting: "Waiting for wake word", hearing: "Hearing you",
  transcribing: "Transcribing", thinking: "Thinking", speaking: "Speaking" };
let lastSaid = "";
const lastSaidHtml = () => (lastSaid ? `“${escapeHtml(lastSaid)}”` : "");

function statusPill() {
  const state = app.connected ? app.ui : "offline";
  $("statusPill").dataset.state = state;
  $("spState").textContent = app.connected ? PILL[app.ui] || "Ready" : $("connText").textContent || "Offline";
}

function caption(html) {
  $("caption").innerHTML = html;
  voice.setCaption(html);
}

function updateSend() {
  const busy = app.generating || player.playing;
  sendBtn.classList.toggle("stop", busy);
  sendBtn.innerHTML = "";
  if (busy) { sendBtn.textContent = "Stop"; sendBtn.setAttribute("aria-label", "Stop"); sendBtn.disabled = false; }
  else if (textPending) { sendBtn.append(h("span", { class: "spin", "aria-hidden": "true" })); sendBtn.setAttribute("aria-label", "Sending"); sendBtn.disabled = true; }
  else { sendBtn.textContent = "Send"; sendBtn.setAttribute("aria-label", "Send message"); sendBtn.disabled = !input.value.trim(); }
  $("quickChips").classList.toggle("away", !!input.value.trim());   // back once the box is empty again
}

function iconEl(name) { const s = h("span"); s.innerHTML = `<svg class="i" aria-hidden="true"><use href="#i-${name}"/></svg>`; return s.firstChild; }

const COMMAND_ICON = { stop: "⏹", repeat: "🔁", volume_up: "🔊", volume_down: "🔉", slower: "🐢", faster: "⚡", cancel_timer: "⏱" };

function runCommand(m) {
  switch (m.name) {
    case "stop": interrupt(); break;
    case "repeat": {
      const last = chat.lastAssistant();
      if (!last) { toast("There's nothing to repeat yet", { type: "info" }); return; }
      emit("replay", last);
      break;
    }
    case "volume_up": case "volume_down": {
      const v = player.setVolume((prefs.volume ?? 1) + (m.name === "volume_up" ? 0.25 : -0.25));
      savePrefs({ volume: v });
      m.label += ` · ${Math.round(v * 100)}%`;
      break;
    }
    case "slower": case "faster": {
      const sp = Math.round(Math.min(1.4, Math.max(0.7, prefs.speed + (m.name === "faster" ? 0.1 : -0.1))) * 100) / 100;
      savePrefs({ speed: sp });
      drawer.syncSettingsForm();
      sendSettings();
      m.label += ` · ${sp.toFixed(2)}×`;
      break;
    }
    case "cancel_timer": {
      const n = timers.cancelAll();
      if (!n) { toast("No timers are running", { type: "info" }); return; }
      break;
    }
    default: return;
  }
  cue("tick");
  toast(`${COMMAND_ICON[m.name] || "✓"} ${m.label}`, { type: "ok", timeout: 1800 });
  caption(`<b>${escapeHtml(m.text || "")}</b>`);
}

async function snooze(text) {
  const d = new Date(Date.now() + 10 * 60000);
  const p = (n) => String(n).padStart(2, "0");
  try {
    await api.addReminder(text, `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`);
    toast("Snoozed for 10 minutes", { type: "ok", timeout: 2000 });
    drawer.refreshPersonal();
  } catch (e) { toast("Couldn't snooze: " + e.message, { type: "error" }); }
}

function setChatTitle(title) {
  const t = title || "New chat";
  $("chatTitle").textContent = t;
  $("chatTitle").title = t;
  document.title = title ? `${title} · Saathi` : "Saathi";
}

function moreMenuItems() {
  const c = app.conversationId ? sidebar.get(app.conversationId) : null;
  const dark = isDark();
  return [
    { label: "New conversation", icon: "plus", run: newChat },
    ...(c ? ["sep", ...sidebar.chatMenu(c)] : []),
    "sep",
    { label: "Timers & reminders", icon: "panel", run: () => drawer.open("timers") },
    { label: "Lists & notes", icon: "panel", run: () => drawer.open("personal") },
    { label: "Docs", icon: "clip", run: () => drawer.open("docs") },
    { label: "Settings", icon: "panel", run: () => drawer.open("settings") },
    "sep",
    { label: "Voice mode (full screen)", icon: "wave", run: () => voice.openVoice() },
    prefs.mic_mode === "ptt"
      ? { label: "Switch to hands-free", icon: "mic", run: () => setMicMode("handsfree") }
      : { label: "Switch to push-to-talk", icon: "mic", run: () => setMicMode("ptt") },
    { label: prefs.mute ? "Unmute voice replies" : "Mute voice replies", icon: prefs.mute ? "speaker" : "mute", run: () => setMute(!prefs.mute) },
    { label: dark ? "Light theme" : "Dark theme", icon: dark ? "sun" : "moon",
      run: () => { savePrefs({ theme: dark ? "light" : "dark" }); applyTheme(); drawer.syncSettingsForm(); } },
    translate.menuItem(),
    ...(!$("installBtn").hidden ? [{ label: "Install app", icon: "download", run: () => $("installBtn").click() }] : []),
    { label: "Keyboard shortcuts", icon: "keyboard", run: showShortcuts },
  ];
}

function chatMenuItems() {
  const c = app.conversationId ? sidebar.get(app.conversationId) : null;
  const items = [{ label: "New chat", icon: "plus", run: newChat }];
  if (c) items.push("sep", ...sidebar.chatMenu(c));
  items.push("sep", translate.menuItem());
  items.push({ label: "Keyboard shortcuts", icon: "keyboard", run: showShortcuts });
  return items;
}

async function renameChat(c) {
  const r = await ask({ title: "Rename chat", confirm: "Save", input: { value: c.title, label: "Chat title" } });
  if (r.ok && r.value !== c.title) sidebar.renameTo(c, r.value);
}

function showShortcuts() {
  const d = $("shortcutsDialog");
  d.showModal();
  $("shortcutsClose").focus();
}

function setModelBadge(model) { $("modelBadge").textContent = model || ""; $("modelBadge").title = `Gemini model: ${model}`; }

// ====================================================================== interrupt / stop
function interrupt() {
  player.stop(120);   // quick fade, no click
  const el = turnEl[app.activeTurn];
  if (el && !el.classList.contains("done")) { el.classList.add("interrupted"); chat.finishMeta(el, null, null, null, null); }
  if (app.generating || app.ui === "thinking" || app.ui === "transcribing") send({ type: "interrupt" });
  app.dropBelow = app.activeTurn + 1;
  app.generating = false;
  textPending = false;
  pendingBarge = null;
  setUi(restState());
}

// ====================================================================== mic events
function echoGuardActive() { return prefs.echo_guard && !app.headphones && player.playing; }

// Speech while Saathi talks (or just after) has to last a moment before it counts, so a cough, a door or
// Saathi's own echo doesn't cut the reply off. Frames are 32 ms.
const BARGE = { guarded: { p: 0.85, frames: 6 }, plain: { p: 0.6, frames: 5 } };
const ECHO_TAIL_MS = 600;   // the room still rings for a moment after playback stops

on("speech-start", () => {
  ignoreSpeech = false;
  if (player.playing || app.generating) {
    if (!prefs.barge_in) { ignoreSpeech = true; return; }
    pendingBarge = { n: 0, stop: true, ...(echoGuardActive() ? BARGE.guarded : BARGE.plain) };   // confirm in vad-prob
    return;
  }
  if (prefs.echo_guard && !app.headphones && performance.now() - player.idleAt < ECHO_TAIL_MS) {
    pendingBarge = { n: 0, stop: false, ...BARGE.guarded };   // probably the tail of our own voice
    return;
  }
  if (!wake.asleep()) setUi("hearing");   // waiting for "Hey Saathi": background talk doesn't light up the UI
});

on("vad-prob", (p) => {
  if (!pendingBarge) return;
  pendingBarge.n = p > pendingBarge.p ? pendingBarge.n + 1 : Math.max(0, pendingBarge.n - 1);
  if (pendingBarge.n < pendingBarge.frames) return;
  const { stop } = pendingBarge;
  pendingBarge = null;
  if (stop) interrupt();
  if (!wake.asleep()) setUi("hearing");
});

on("vad-adapt", (pos) => {
  $("vadAuto").hidden = pos == null;
  $("vadAuto").textContent = pos == null ? "" : `Noisy room: raised to ${pos.toFixed(2)} for now`;
});

on("mic-health", ({ level, text }) => {
  toast(text, { type: level === "error" || level === "warn" ? "error" : "info", timeout: level === "ok" ? 2000 : 7000 });
  if (level === "error" && app.listening) { mic.pauseHandsFree(); setUi("idle"); }
});

on("speech-end", ({ audio }) => {
  if (ignoreSpeech) { ignoreSpeech = false; return; }
  if (pendingBarge) { pendingBarge = null; return; } // never confirmed -> probably our own voice
  sendAudio(audio);
});

on("misfire", () => { pendingBarge = null; if (!player.playing && !app.generating) setUi(restState()); });
on("level", (v) => micBtn.style.setProperty("--lvl", (v || 0).toFixed(3)));
on("ptt-start", () => { if (player.playing || app.generating) interrupt(); micBtn.classList.add("ptt-hold"); setUi("hearing"); });
on("ptt-end", ({ audio }) => {
  micBtn.classList.remove("ptt-hold");
  if (audio.length < 16000 * (prefs.vad_min_ms / 1000)) { setUi(restState()); caption("Hold a little longer while you speak"); return; }
  sendAudio(audio);
});

function sendAudio(audio) {
  lastActive = Date.now();
  if (!ws || ws.readyState !== 1) { toast("Not connected to the server", { type: "error" }); setUi(restState()); return; }
  pendingStart = performance.now();
  pendingVoice = true;
  if (wake.asleep() && !player.playing && !app.generating) {
    send({ type: "audio_meta", wake: true });   // only answer if it starts (or ends) with "Hey Saathi"
    ws.send(audio.slice().buffer);
    setUi(restState());
    return;
  }
  ws.send(audio.slice().buffer); // Float32 PCM @ 16 kHz
  setUi("transcribing");
}

async function toggleMic() {
  player.ensure();
  if (prefs.mic_mode === "ptt") return;
  try {
    if (app.listening) { mic.pauseHandsFree(); setUi("idle"); return; }
    if (!(await pwa.ensureMicPermission())) { setUi("idle"); return; }  // first-run explainer / "blocked" help
    caption("Loading voice detector…");
    await mic.startHandsFree();
    setUi("listening");
  } catch (err) {
    console.error(err);
    app.listening = false;
    setUi("idle");
    if (!(await pwa.handleMicError(err))) toast(`Microphone error: ${err.message || err}`, { type: "error", timeout: 10000 });
  }
}

async function pttError(err) {
  if (!(await pwa.handleMicError(err))) toast(`Microphone error: ${err.message || err}`, { type: "error" });
}

function setMicMode(mode) {
  savePrefs({ mic_mode: mode });
  document.querySelectorAll(".mode-toggle button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.mode === mode)));
  if (mode === "ptt") { mic.pauseHandsFree(); app.listening = false; } else mic.releasePtt();
  micBtn.title = mode === "ptt" ? "Hold to talk (or hold Space)" : "Microphone";
  setUi(restState());
  if (mode === "ptt") caption("Hold the mic or <kbd>Space</kbd> to talk");
}

// ====================================================================== text input
function sendText(text) {
  text = (text || "").trim();
  if (!text) return;
  player.ensure();
  if (player.playing || app.generating) interrupt();
  if (!app.connected && offlineTurn(text)) { input.value = ""; autogrow(); updateSend(); return; }
  if (!send({ type: "text", text })) { toast("Not connected to the server", { type: "error" }); return; }
  pendingStart = performance.now();
  pendingVoice = false;
  textPending = true;
  input.value = "";
  autogrow();
  updateSend();
}

// ---- offline: timers, lists, notes, panels, theme and hand-offs (call, maps, UPI...) still work here
// (actions/intents.js). Online, the same commands go through the server so they are spoken and saved.
function offlineTurn(text) {
  const it = intents.parse(text, { contacts: contacts.book() });
  if (!it) return false;
  const lang = prefs.lang_mode === "hi" ? "hi" : "en";
  const tools = [];
  let say = "";
  const undo = (message, run) => toast(message, { timeout: 6000, action: { label: "Undo", run } });
  switch (it.action) {
    case "timer.start": {
      const t = timers.start(it.params.seconds, it.params.label);
      say = `Timer set for ${timers.fmt(it.params.seconds * 1000)}${it.params.label ? ` (${it.params.label})` : ""}.`;
      undo("Timer started", () => timers.cancel(t.id));
      break;
    }
    case "timer.cancel": { const n = timers.cancelAll(); say = n ? "Timers cancelled." : "No timers running."; break; }
    case "panel.open": drawer.open(it.target); say = "Opened."; break;
    case "theme.set": {
      const before = prefs.theme;
      savePrefs({ theme: it.target }); applyTheme(); drawer.syncSettingsForm();
      say = `${it.target === "dark" ? "Dark" : "Light"} theme on.`;
      undo("Theme changed", () => { savePrefs({ theme: before }); applyTheme(); drawer.syncSettingsForm(); });
      break;
    }
    case "note.add": api.addNote(it.params.text).catch(() => {}); say = "Noted. It will sync when you're back online."; break;
    case "list.add": {
      const list = api.cachedLists().find((l) => l.name.toLowerCase().includes(it.target) || it.target.includes(l.name.toLowerCase()));
      if (!list) { say = `I can't find a “${it.target}” list on this device. Try again when you're back online.`; break; }
      for (const item of it.params.items) api.addListItem(list.id, item).catch(() => {});
      say = `Added ${it.params.items.join(", ")} to ${list.name}. It will sync when you're back online.`;
      break;
    }
    default:   // hand-offs: the card does the rest
      if (it.action === "copy") copyLastReply().then((ok) => ok && toast("Copied", { timeout: 1500 }));
      tools.push({ name: "device", label: it.target && it.target !== "last_reply" ? it.target : "", status: "ok",
        card: { kind: "device", intent: it } });
      say = device.reply(device.resolve(it), lang);
  }
  chat.append(chat.userMessage({ text, created_at: new Date().toISOString() }));
  chat.append(chat.assistantMessage({ text: say, created_at: new Date().toISOString(), meta: { tools, route: "local" } }));
  return true;
}

/** "copy that": the last finished reply. Resolves true when it was copied. */
async function copyLastReply() {
  const done = [...document.querySelectorAll("#msgList .msg.assistant.done")];
  const text = (done.at(-1)?._raw || done.at(-1)?.querySelector(".md")?.innerText || "").trim();
  return text ? copyToClipboard(text) : false;
}

function autogrow() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 200) + "px";
}

// ====================================================================== conversations
let hasMore = false, loadingOlder = false;
const SCROLL_KEY = "saathi.scroll";

function saveScroll() {
  if (!app.conversationId) return;
  try {
    const m = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "{}");
    m[app.conversationId] = chat.nearBottom() ? "bottom" : $("messages").scrollTop;
    sessionStorage.setItem(SCROLL_KEY, JSON.stringify(m));
  } catch { /* ignore */ }
}

function restoreScroll(id) {
  let pos = "bottom";
  try { pos = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "{}")[id] ?? "bottom"; } catch { /* ignore */ }
  if (pos === "bottom") chat.scrollToBottom(false); else $("messages").scrollTop = pos;
}

function setHash(id) {
  const url = id ? `#c=${id}` : location.pathname;
  history.replaceState(null, "", url);
  try { localStorage.setItem("saathi.lastConversation", id || ""); } catch { /* ignore */ }
}

async function openConversation(id, force = false) {
  if (!id) return newChat();
  if (!force && id === app.conversationId && $("msgList").children.length) { closeMobileSidebar(); return; }
  saveScroll();
  if (player.playing || app.generating) interrupt();
  app.conversationId = id;
  setHash(id);
  send({ type: "bind", conversation_id: id });
  chat.clear();
  $("empty").hidden = true;
  $("msgInner").hidden = false;
  $("msgList").innerHTML = '<div class="skeleton" style="height:48px;width:60%;margin-left:auto"></div><div class="skeleton" style="height:80px;width:85%"></div>';
  sidebar.render();
  closeMobileSidebar();
  try {
    const r = await api.messages(id);
    if (app.conversationId !== id) return;
    $("msgList").innerHTML = "";
    chat.renderHistory(r.messages);
    hasMore = r.has_more;
    restoreScroll(id);
    setChatTitle(sidebar.title(id) || "Chat");
  } catch (e) {
    $("msgList").innerHTML = "";
    chat.updateEmpty();
    toast("Could not load this chat: " + e.message, { type: "error" });
    if (/not found/i.test(e.message)) newChat();
  }
}

function newChat() {
  saveScroll();
  if (player.playing || app.generating) interrupt();
  app.conversationId = null;
  setHash(null);
  send({ type: "bind", conversation_id: null });
  chat.clear();
  hasMore = false;
  sidebar.render();
  setChatTitle(null);
  closeMobileSidebar();
  input.focus();
}

async function loadOlder() {
  if (!hasMore || loadingOlder || !app.conversationId) return;
  const before = chat.oldestId();
  if (!before) return;
  loadingOlder = true;
  $("loadingOlder").hidden = false;
  try {
    const id = app.conversationId;
    const r = await api.messages(id, before);
    if (id === app.conversationId) { chat.renderHistory(r.messages, { prepend: true }); hasMore = r.has_more; }
  } catch { /* retry on next scroll */ }
  loadingOlder = false;
  $("loadingOlder").hidden = true;
}

// ====================================================================== app actions (voice commands)
// The web executor (js/actions/executor.js) runs voice actions; these hooks connect it to Saathi's own UI.
const PANEL_TAB = { notes: "personal", documents: "docs", settings: "settings", latency: "latency" };

function afterReply(fn) {
  // wait until the spoken confirmation has finished, so e.g. "new chat" doesn't cut it off
  const t0 = Date.now();
  const tick = () => ((app.generating || player.playing) && Date.now() - t0 < 15000 ? setTimeout(tick, 200) : fn());
  setTimeout(tick, 300);
}

function showChats() {
  const mobile = window.matchMedia("(max-width: 767px)").matches;
  const shown = mobile ? $("app").classList.contains("sb-mobile-open") : !$("app").classList.contains("sb-collapsed");
  if (!shown) toggleSidebar();
}

function setLanguage(mode) {
  savePrefs({ lang_mode: mode });
  $("langMode").value = mode;
  drawer.syncSettingsForm();
  sendSettings();
}

function configureActions() {
  actions.configure({
    afterReply,
    fontSize: prefs.font_size,
    saveFontSize: (size) => savePrefs({ font_size: size }),
    scroller: () => $("messages"),
    openPage(page) {
      if (page === "close") { drawer.close(); return true; }
      if (page === "chat") { drawer.close(); closeMobileSidebar(); input.focus(); return true; }
      if (page === "chats") { showChats(); return true; }
      if (page === "voice") { voice.openVoice(); return true; }
      if (PANEL_TAB[page]) { drawer.open(PANEL_TAB[page]); return true; }
      return false;
    },
    offerLink(url, name) {
      toast(`Open ${name || url}?`, { timeout: 15000, action: { label: "Open", run: () => window.open(url, "_blank", "noopener") } });
    },
    pageText() {   // the latest messages (what "read this" / "summarize this" usually means here)
      const msgs = [...document.querySelectorAll("#msgList .msg")].slice(-6);
      return msgs.map((m) => m.querySelector(".body, .text")?.innerText || m.innerText).join("\n\n");
    },
    copyLastReply,
    searchInput: () => $("convSearch"),
    showResults: showChats,
    results: () => [...document.querySelectorAll("#convList .conv-open")],
    getTheme: () => prefs.theme,
    setTheme(mode) {
      if (!["dark", "light", "system"].includes(mode)) return;
      savePrefs({ theme: mode }); applyTheme(); drawer.syncSettingsForm();
    },
    getLanguage: () => prefs.lang_mode,
    setLanguage,
    getMute: () => prefs.mute,
    setMute,
    newChat,
    voiceMode(open) {
      if (open && !voice.isOpen()) voice.openVoice();
      else if (!open && voice.isOpen()) voice.closeVoice();
    },
  });
}

// ====================================================================== sidebar / theme / layout
function toggleSidebar() {
  if (window.matchMedia("(max-width: 767px)").matches) {
    const open = !$("app").classList.contains("sb-mobile-open");
    $("app").classList.toggle("sb-mobile-open", open);
    $("scrim").hidden = !open;
    if (open) $("convSearch").focus();
  } else {
    const c = !$("app").classList.contains("sb-collapsed");
    $("app").classList.toggle("sb-collapsed", c);
    savePrefs({ sidebar_collapsed: c });
  }
}
function closeMobileSidebar() {
  $("app").classList.remove("sb-mobile-open");
  if (!(drawer.isOpen() && window.matchMedia("(max-width: 767px)").matches)) $("scrim").hidden = true;
}

function setMute(m) {
  savePrefs({ mute: m });
  $("muteBtn").setAttribute("aria-pressed", String(m));
  setIcon($("muteBtn"), m ? "mute" : "speaker");
  $("muteBtn").setAttribute("aria-label", m ? "Unmute voice replies" : "Mute voice replies");
  if (m) player.stop();
  drawer.syncSettingsForm();
  sendSettings();
}

async function pollHealth() {
  try {
    const hh = await api.health();
    const done = showLoad(hh.load);
    if (hh.version) $("appVersion").textContent = `v${hh.version} · free & open source`;
    $("healthInfo").textContent = `STT ${hh.stt.engine} · TTS ${hh.tts.engine}${hh.tts.sample_rate ? ` (${hh.tts.sample_rate} Hz)` : ""} · fallback LLM ${hh.fallback}` +
      (hh.load.errors.length ? " · Errors: " + hh.load.errors.join(" | ") : "");
    if (!done) setTimeout(pollHealth, 1500);
    else {
      loadConfig();
      drawer.refreshDocs();
    }
  } catch { setTimeout(pollHealth, 3000); }
}

async function loadConfig() {
  try {
    app.config = await api.config();
    drawer.fillSettings(app.config);
    if (!prefs.voice_en) savePrefs({ voice_en: app.config.voice_en });
    if (!prefs.voice_hi) savePrefs({ voice_hi: app.config.voice_hi });
    $("sbUser").textContent = app.config.user || "";
    $("logoutForm").hidden = !app.config.auth;
    greet();
  } catch { /* try later */ }
}

function greet() {
  const hr = new Date().getHours();
  const name = app.config && app.config.user ? `, ${app.config.user}` : "";
  $("greeting").textContent = (hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : "Good evening") + name;
}

// ====================================================================== offline queue (core/api.js)
async function syncOffline() {
  if (!queuedCount()) return;
  const n = await flushQueue();
  if (!n) return;
  toast(`Synced ${n} change${n > 1 ? "s" : ""} made while offline`, { type: "ok" });
  drawer.refreshPersonal(); drawer.refreshLists(); drawer.refreshMemories();
}
window.addEventListener("saathi-queued", () => toast("You're offline. Saved on this device; it will sync when you're back online.", { type: "info", timeout: 5000 }));
window.addEventListener("online", syncOffline);

// ====================================================================== header "Hey Saathi" switch + quick chips
function syncWakeToggle() {
  const on = !!prefs.wake_word;
  $("wakeToggle").setAttribute("aria-checked", String(on));
  $("wakeToggle").classList.toggle("on", on);
}

function bindTopBarAndChips() {
  syncWakeToggle();
  // a shorter hint on narrow phones, so it fits on one line
  const fitPlaceholder = () => { if (!app.translate) input.placeholder = matchMedia("(max-width: 480px)").matches ? "Ask Saathi…" : "Ask Saathi in Hinglish, Hindi, or English…"; };
  fitPlaceholder();
  matchMedia("(max-width: 480px)").addEventListener("change", fitPlaceholder);
  $("wakeToggle").addEventListener("click", () => {
    savePrefs({ wake_word: !prefs.wake_word });
    drawer.syncSettingsForm();
    emit("settings-changed", "wake_word");
    // (with the mic off, the settings-changed handler already says "turn on the mic")
    if (!prefs.wake_word || app.listening) {
      toast(prefs.wake_word ? `Wake word on: say “Hey ${wake.assistantName()}” to talk` : "Wake word off: Saathi answers whatever you say",
        { type: "info", timeout: 2500 });
    }
  });
  $("quickChips").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.open) {
      drawer.open(b.dataset.open);
      const target = b.dataset.focus ? $(b.dataset.focus) : $("panel-personal").querySelector(".list-sec .inline-form input") || $("listName");
      setTimeout(() => target?.focus(), 150);
    }
    else sendText(b.dataset.say);
  });
  // the chips step aside while you type
  input.addEventListener("input", () => $("quickChips").classList.toggle("away", !!input.value.trim()));
}

// ====================================================================== wiring
function wire() {
  // suggestions
  const sug = $("suggest");
  for (const [text, sub, emoji, tone] of SUGGESTIONS) {
    sug.append(h("button", { type: "button", class: `sg tone-${tone}`, onclick: () => sendText(text) },
      h("i", { class: "sg-ico", "aria-hidden": "true", text: emoji }),
      h("span", { class: "sg-text" }, h("b", { text }), h("small", { text: sub }))));
  }

  // composer
  input.addEventListener("input", () => { autogrow(); updateSend(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendText(input.value); }
  });
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    if (app.generating || player.playing) interrupt(); else sendText(input.value);
  });
  $("attachBtn").addEventListener("click", () => $("attachInput").click());
  $("attachInput").addEventListener("change", (e) => { drawer.upload(e.target.files); e.target.value = ""; });

  // mic
  micBtn.addEventListener("click", () => { if (prefs.mic_mode !== "ptt") toggleMic(); });
  micBtn.addEventListener("pointerdown", (e) => {
    if (prefs.mic_mode !== "ptt") return;
    e.preventDefault();
    micBtn.setPointerCapture(e.pointerId);
    player.ensure();
    mic.pttDown().catch(pttError);
  });
  const up = () => { if (prefs.mic_mode === "ptt") mic.pttUp(); };
  micBtn.addEventListener("pointerup", up);
  micBtn.addEventListener("pointercancel", up);
  document.querySelectorAll(".mode-toggle button").forEach((b) => b.addEventListener("click", () => setMicMode(b.dataset.mode)));
  $("muteBtn").addEventListener("click", () => setMute(!prefs.mute));

  // header
  $("langMode").value = prefs.lang_mode;
  $("langMode").addEventListener("change", (e) => { savePrefs({ lang_mode: e.target.value }); drawer.syncSettingsForm(); sendSettings(); });
  $("themeBtn").addEventListener("click", () => { savePrefs({ theme: isDark() ? "light" : "dark" }); applyTheme(); drawer.syncSettingsForm(); });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
  $("drawerBtn").addEventListener("click", () => (drawer.isOpen() ? drawer.close() : drawer.open()));
  $("voiceModeBtn").addEventListener("click", () => voice.openVoice());
  $("sbCollapse").addEventListener("click", toggleSidebar);
  $("sbOpen").addEventListener("click", toggleSidebar);
  $("scrim").addEventListener("click", () => { closeMobileSidebar(); if (drawer.isOpen()) drawer.close(); $("scrim").hidden = true; });
  $("newChat").addEventListener("click", newChat);
  // touch screens: tap a message to show its actions (copy, edit, delete...)
  $("msgList").addEventListener("click", (e) => {
    const copy = e.target.closest(".copy-code");
    if (copy) { copyText(copy.parentElement.querySelector("code").innerText, "Code copied"); return; }
    if (!window.matchMedia("(hover: none)").matches || e.target.closest("a, button, textarea, details")) return;
    const msg = e.target.closest(".msg");
    if (!msg || getSelection().toString()) return;
    const on = !msg.classList.contains("show-actions");
    $("msgList").querySelectorAll(".msg.show-actions").forEach((m) => m.classList.remove("show-actions"));
    msg.classList.toggle("show-actions", on);
  });
  $("chatMenuBtn").addEventListener("click", (e) => { e.stopPropagation(); menu($("chatMenuBtn"), chatMenuItems()); });
  $("moreBtn").addEventListener("click", (e) => { e.stopPropagation(); menu($("moreBtn"), moreMenuItems()); });
  $("prefsLink").addEventListener("click", () => drawer.open("settings"));
  translate.init(send);
  $("chatTitle").addEventListener("dblclick", () => { const c = sidebar.get(app.conversationId); if (c) renameChat(c); });
  $("shortcutsLink").addEventListener("click", showShortcuts);
  $("shortcutsClose").addEventListener("click", () => $("shortcutsDialog").close());

  // voice overlay
  voice.init({
    onMic: () => {
      if (prefs.mic_mode === "ptt") setMicMode("handsfree"); // the overlay is hands-free
      toggleMic();
    },
    onStop: interrupt,
  });

  // keyboard
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (player.playing || app.generating) { interrupt(); return; }
      if (voice.isOpen()) { voice.closeVoice(); return; }
      if (drawer.isOpen()) { drawer.close(); $("drawerBtn").focus(); return; }
      closeMobileSidebar();
    }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
    const dialogOpen = !!document.querySelector("dialog[open]");
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      closeMenu();
      if (window.matchMedia("(max-width: 767px)").matches && !$("app").classList.contains("sb-mobile-open")) toggleSidebar();
      else if ($("app").classList.contains("sb-collapsed")) toggleSidebar();
      $("convSearch").focus();
      return;
    }
    if (e.ctrlKey && e.altKey && e.key.toLowerCase() === "n") { e.preventDefault(); newChat(); return; }
    if (!typing && !dialogOpen && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (e.key === "?") { e.preventDefault(); showShortcuts(); return; }
      if (e.key === "/") { e.preventDefault(); input.focus(); return; }
    }
    if (e.code === "Space" && prefs.mic_mode === "ptt" && !typing && !e.repeat && e.target.tagName !== "BUTTON") {
      e.preventDefault();
      player.ensure();
      mic.pttDown().catch(pttError);
    }
  });
  document.addEventListener("keyup", (e) => {
    if (e.code === "Space" && prefs.mic_mode === "ptt") mic.pttUp();
  });

  // bus events from modules
  on("open-conversation", openConversation);
  on("conversation-deleted", (id) => { if (id === app.conversationId) newChat(); });
  on("conversation-renamed", ({ id, title }) => { if (id === app.conversationId) setChatTitle(title); });
  on("rename-chat", renameChat);
  on("followup", (text) => sendText(text));
  on("open-page", (page) => drawer.open({ notes: "personal", documents: "docs", settings: "settings", lists: "lists" }[page] || "personal"));
  on("lists-changed", () => { if (drawer.isOpen()) drawer.refreshLists(); });
  on("personal-changed", () => drawer.refreshPersonal());
  on("edit-message", ({ el, text }) => {
    if (app.generating) { toast("Wait for the reply to finish, then edit.", { type: "info" }); return; }
    player.ensure();
    player.stop();
    // this message and everything after it are replaced by the edited turn
    for (let n = el; n;) { const next = n.nextElementSibling; n.remove(); n = next; }
    chat.relayout();
    if (!send({ type: "edit", message_id: Number(el.dataset.id), text })) {
      toast("Not connected to the server", { type: "error" });
      openConversation(app.conversationId, true);
      return;
    }
    pendingStart = performance.now();
    pendingVoice = false;
    textPending = true;
    updateSend();
  });
  on("delete-message", async (el) => {
    if (app.generating) { toast("Wait for the reply to finish, then delete.", { type: "info" }); return; }
    if (!el.dataset.id || !app.conversationId) return;
    const mine = el.classList.contains("user");
    const r = await ask({ title: mine ? "Delete this message?" : "Delete this reply?",
      body: mine ? "Your message and the reply to it will be deleted." : "Only this reply will be deleted.",
      confirm: "Delete", danger: true });
    if (!r.ok) return;
    try {
      const res = await api.deleteMessage(app.conversationId, el.dataset.id);
      for (const id of res.deleted) $("msgList").querySelector(`.msg[data-id="${id}"]`)?.remove();
      chat.relayout();
      toast("Deleted", { type: "ok", timeout: 1500 });
    } catch (e) { toast("Couldn't delete: " + e.message, { type: "error" }); }
  });
  on("toast", ({ msg, type, timeout }) => toast(msg, { type, timeout }));
  on("replay", (el) => {
    player.ensure();
    player.stop();
    const chunks = msgAudio[el.dataset.id];
    if (chunks && chunks.length) for (const c of chunks) player.play(c.pcm, c.sr);
    else send({ type: "replay", text: el._raw || el.innerText });
  });
  on("regenerate", (el) => {
    if (app.generating) return;
    if (el !== chat.lastAssistant()) { toast("Only the latest reply can be regenerated", { type: "info" }); return; }
    player.stop();
    el.remove();
    chat.updateEmpty();
    pendingStart = performance.now();
    pendingVoice = false;
    send({ type: "regenerate" });
    textPending = true;
    updateSend();
  });
  on("preview", ({ lang, voice: v }) => { player.ensure(); player.stop(); send({ type: "preview", lang, voice: v }); });
  const pushSettings = debounce(sendSettings, 150);
  on("settings-changed", (key) => {
    if (["vad_pos", "vad_silence_ms", "vad_min_ms", "vad_adaptive"].includes(key)) mic.updateVad();
    if (key === "theme") applyTheme();
    if (key === "mute") setMute(prefs.mute);
    if (key === "lang_mode") $("langMode").value = prefs.lang_mode;
    if (key === "wake_word") {
      syncWakeToggle();
      wake.sleep();
      if (["listening", "waiting"].includes(app.ui)) setUi(restState());
      if (prefs.wake_word && !app.listening && prefs.mic_mode !== "ptt") toast("Turn on the mic, then say “Hey " + wake.assistantName() + "”", { type: "info" });
    }
    pushSettings();
  });
  on("data-cleared", () => { newChat(); sidebar.refresh(); drawer.refreshPersonal(); drawer.refreshDocs(); });

  window.addEventListener("beforeunload", saveScroll);
}

// ====================================================================== boot
function boot() {
  applyTheme();
  player.setVolume(prefs.volume ?? 1);
  timers.init();
  configureActions();
  if (prefs.sidebar_collapsed && !window.matchMedia("(max-width: 767px)").matches) $("app").classList.add("sb-collapsed");
  wire();
  drawer.init();
  bindTopBarAndChips();
  sidebar.init();
  chat.initScroll(loadOlder);
  setMute(prefs.mute);
  setMicMode(prefs.mic_mode);
  const fromHash = (location.hash.match(/c=([\w-]+)/) || [])[1];
  let last = "";
  try { last = localStorage.getItem("saathi.lastConversation") || ""; } catch { /* ignore */ }
  const startId = fromHash || last || null;
  chat.clear();
  greet();
  if (startId) openConversation(startId); else setUi("idle");
  connect();
  pwa.registerServiceWorker((apply) => toast("A new version of Saathi is ready.", { type: "info", timeout: 0, action: { label: "Reload", run: apply } }));
  pwa.initInstall();
  if (new URLSearchParams(location.search).get("voice") === "1") voice.openVoice();  // app shortcut "Voice mode"
  pollHealth();
  drawer.loadModels("");
  drawer.refreshPersonal();
}

boot();
