# Architecture

## How a voice turn works

```
 Browser (Chrome/Edge)                                  Python server (FastAPI)
┌─────────────────────────────┐ Float32 PCM 16 kHz ┌──────────────────────────────────────────────────┐
│ Mic → Silero VAD (WASM)     │ ─────────────────► │ STT  hybrid router                                │
│   or push-to-talk           │                    │   English → Parakeet-TDT-0.6B-v3 (ONNX int8)      │
│ Barge-in → "interrupt"      │                    │   Hindi/Hinglish → Whisper-Hinglish (CTranslate2) │
│                             │ JSON events +      │ LLM  Gemini (streaming) ⇄ parallel tools, cache   │
│ Gapless int16 PCM player ◄──┼── binary frames ── │   ↓ chunker: first chunk 4–10 words               │
│ Chats · chips · citations   │  {turn,seq,rate}   │ TTS  Supertonic-3 (ONNX): the next chunk is made  │
│ Docs · notes · settings     │                    │      while the previous one plays                 │
└─────────────────────────────┘                    │ SQLite: conversations, messages, notes, reminders │
                                                   └──────────────────────────────────────────────────┘
```

1. The browser's voice detector (Silero VAD, running in WASM) decides when you have finished speaking, then sends
   the audio over the WebSocket.
2. The **hybrid STT router** tries Parakeet first (very fast, English only). If its confidence is low or the text
   isn't English, Whisper-Hinglish runs instead. After a Hindi turn, Whisper goes first.
3. Gemini streams its reply and may call tools, in parallel. Tool results are cached for a short time.
4. A **sentence chunker** cuts the first 4–10 words as soon as they arrive. Supertonic synthesizes each chunk while
   the previous one plays, so speech starts before the reply is finished.
5. Audio goes back as binary frames. If you talk over Saathi, the turn is cancelled and the conversation rolls back.

**Device hand-offs** (call, WhatsApp, SMS, email, Maps, rides, UPI, calendar, copy / share): after speech-to-text,
`agent/handoff.py` runs a cheap regex. On a hit the server asks the page (`ui_action` "parse_intent"), whose parser
(`js/actions/intents.js`) returns `{action, target, params, fallbackUrl, status}`. Saathi then speaks a short reply
with its own TTS and saves a `device` card in the chat. If the page finds nothing, the turn goes on to Gemini. Saved
numbers and UPI IDs stay in the browser. Offline, the page runs the same parser on typed text by itself.

**Language handling**: speech-to-text produces romanized Hinglish, but the Hindi voice needs Devanagari. Each turn
tells Gemini the detected language ("English in → English out; Hindi/Hinglish in → Devanagari out"). A sentence
that still comes back in romanized Hindi is rewritten into Devanagari once before it is spoken.

## Models

| Stage | Model | Notes |
|---|---|---|
| VAD | Silero VAD v5 (`@ricky0123/vad-web` 0.0.29) | Runs in the browser. 500 ms of silence ends a turn |
| STT (English) | `nvidia/parakeet-tdt-0.6b-v3`, int8 ONNX via `onnx-asr` | Fast and accurate English. No Hindi |
| STT (Hindi/Hinglish) | `Oriserve/Whisper-Hindi2Hinglish-Swift` on CTranslate2 | Converted once; about 4× faster than transformers |
| LLM | Gemini Flash (free tier) | Falls back to Flash-Lite on 429 and skips the main model for 60 s |
| TTS | Supertone Supertonic-3 (ONNX, 44.1 kHz) | 31 languages including Hindi, voices F1–F5 / M1–M5 |
| TTS fallback | Kokoro-82M → Windows SAPI | Used automatically if Supertonic fails to load |
| Embeddings | `intfloat/multilingual-e5-small` | Dense + BM25 + reciprocal rank fusion; optional reranker |

## Project layout

```
backend/
  main.py           creates the FastAPI app: middleware, routers, background tasks
  startup.py        loads the speech models in a background thread
  api/              REST routes: chats, notes (+ reminders), lists, memory, push, docs, system, pages, pwa
  ws/               the /ws endpoint and the voice Session (one per tab: STT -> Gemini -> TTS)
  agent/            Gemini (llm.py), document search (rag.py), commands, cards, brief, memory, handoff trigger
  voice/            speech-to-text, text-to-speech, wake word
  actions/          FunctionGemma voice actions: registry, model client, parser, validator, gate
  tools/            tools Gemini can call: weather, cricket, web, notes, reminders, lists, app control
  storage/          SQLite stores; use storage.db and storage.chats
  services/         push notifications and the reminder loop
  core/             config, security, wire protocol, text helpers, Cloud Storage sync
frontend/
  index.html, offline.html, manifest.webmanifest, sw.js
  css/style.css
  js/main.js        entry point: WebSocket, turns, mic events, wiring
  js/core/          api client, state, DOM helpers, dialogs, toasts, status banner
  js/voice/         mic + VAD, audio playback, voice mode, sound cues, wake word
  js/chat/          messages, answer cards, sidebar
  js/panels/        the drawer and one file per tab (docs, notes, lists, settings, latency)
  js/features/      timers, push, PWA install, theme, translate bar
  js/actions/       browser executor for voice actions; intents.js (local command parser), handoff.js
                    (tel:, wa.me, Maps, ride and upi:// links), contacts.js (on-device), qr.js
  icons/            app icons (scripts/setup/make_icons.py)
scripts/
  setup/            download models, fetch browser files, check the system, make icons
  eval/             STT / agent / action evals and the latency benchmark
  finetune/         FunctionGemma training data generator
tests/              pytest suite, js/ (node:test), eval/ (manifest + audio clips)
deploy/             Docker entrypoint, Cloud Run script and guide
data/               runtime data, not in git except data/docs/about-me.md
```

## REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/healthz` | Liveness (public). On Cloud Run use `/health`: Google answers `/healthz` itself |
| GET | `/api/health` | Version and model-loading status |
| GET | `/api/config`, `/api/models` | UI settings and available Gemini models |
| GET, POST | `/api/conversations` | List or create chats |
| PATCH, DELETE | `/api/conversations/{id}` | Rename/pin or delete a chat |
| GET | `/api/conversations/{id}/messages?before=&limit=` | Message history (paged) |
| DELETE | `/api/conversations/{id}/messages/{mid}` | Delete a message (your message also deletes its reply) |
| GET | `/api/conversations/{id}/export` | Download the chat as Markdown |
| GET, POST | `/api/docs` | List or upload documents |
| DELETE | `/api/docs/{name}` | Remove a document |
| GET, POST | `/api/notes`, `/api/reminders` | Notes and pending reminders; add one (`{text}`, `{text, due_at}`) |
| PATCH | `/api/notes/{id}`, `/api/reminders/{id}` | Edit a note's text, or a reminder's text and time |
| DELETE | `/api/notes/{id}`, `/api/reminders/{id}` | Delete a note or cancel a reminder |
| GET, POST | `/api/lists` | Lists with their items; create a list (`{name}`) |
| DELETE | `/api/lists/{id}` | Delete a list |
| POST, PATCH, DELETE | `/api/lists/{id}/items[/{item}]` | Add items (`{text}`, comma-separated), tick/edit, remove |
| POST | `/api/lists/{id}/clear-done` | Remove ticked items |
| GET | `/api/brief?lang=` | Today's brief (data + text) |
| GET, POST, PATCH, DELETE | `/api/memories[/{id}]` | Facts Saathi remembers about the user |
| POST | `/api/reminders/{id}/rung` | The Android app rang it: mark done / move a repeating one on |
| POST | `/api/reminders/{id}/snooze` | Ring again in `minutes` (from a notification) |
| GET, POST | `/api/push/key`, `/api/push/subscribe`, `/api/push/unsubscribe`, `/api/push/test` | Web Push |
| DELETE | `/api/data[?docs=true]` | Clear all chats, notes and reminders (and optionally docs) |
| GET, POST | `/login`, `/logout` | Only when `APP_PASSWORD` is set |

## WebSocket protocol (`/ws`)

- **Client → server**: binary Float32 PCM at 16 kHz (one voice turn), or JSON messages: `text`, `interrupt`, `bind`,
  `settings`, `regenerate`, `edit` (`message_id`, `text`: replace that message and everything after it), `preview`,
  `replay`, `latency`, `reset`, `ping`, `action_result` (voice actions).
- **Server → client**: JSON events (`hello`, `status`, `transcript`, `assistant_delta`, `tool`, `tool_result`
  (with a `card` for weather, cricket, reminders and notes, see `backend/agent/cards.py`), `followups` (one-tap next
  questions, sent while the reply is spoken), `assistant_done`, `reminder`, `error`, …) and binary audio frames.
  `GET /api/cricket?q=` refreshes a cricket card. `command` carries an instant voice control (`backend/agent/commands.py`:
  stop, repeat, volume, speed, cancel timers) that the browser applies; nothing is saved for it.
- **Wake word** (`backend/voice/wake.py`): `{"type": "audio_meta", "wake": true}` before a binary frame means "only if it
  is addressed to Saathi". The server answers `wake_miss` (dropped), `wake` (just the name: the browser listens
  for the request) or runs the turn without the name. Wake-gated frames never interrupt a running turn.
- **Translate mode**: `{"type": "translate", "target": "auto" | "en" | "hi" | null}` (or the voice command)
  sets it for the session; the server confirms with `mode`. Each turn is then translated (`agent.translate`) and
  spoken, with a `translate` card; it isn't added to Gemini's chat context.
- **Audio frame**: a 16-byte header `<IIIBBH` (turn, seq, sample rate, kind, flags, reserved) followed by int16 PCM.
  The kinds are 0 reply, 1 filler, 2 reminder, 3 voice preview. See `backend/core/protocol.py`.
