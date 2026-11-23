# Local action router (FunctionGemma)

An optional, on-device model that handles **simple one-step commands without calling Gemini**. It covers notes,
reminders, time, weather, cricket scores and app/PC actions (theme, panels, new chat, mute, voice mode, websites,
opening programs, writing in Notepad). It's off by default (`ROUTER_ENABLED=0`).

The app and PC actions are ordinary tools (`app/tools/actions.py`), so **Gemini can use them too**: with the
router off, "dark mode on karo" still works through Gemini. App actions return a `ui_action` that the server
forwards to the browser over the WebSocket; the browser applies it.

```
transcript ─► pre-check ─► FunctionGemma ─► parse call ─► validate ─► run tool ─► template reply ─► speech
                 │              │                │             │            │
                 └──────────────┴────────────────┴─────────────┴────────────┴──► Gemini (unchanged)
```

## How a turn is decided

1. **Pre-check (no model, about 0 ms).** The router is skipped when the request:
   - has no action words (note, remind, mausam, baje, score…);
   - mentions documents, search or news;
   - asks for reasoning ("why", "explain", "compare", "should I");
   - has several steps ("and then", "aur phir", two different actions);
   - or is longer than `ROUTER_MAX_WORDS`.
2. **Model.** FunctionGemma-270M gets the whitelisted tools (`ROUTER_TOOLS`), rendered by its **own chat
   template**, plus the required system line *"You are a model that can do function calling with the following
   functions"*. The current local time is added after the user's words. Decoding is greedy:
   - It must start with `<start_function_call>call`, or it stops at once (no call).
   - It ends at `<end_function_call>`.
   - The fixed part of the prompt (instructions and tool declarations) is cached once, so only your words are processed per request.
3. **Parse** `call:name{key:<escape>text<escape>,n:5}`. No call, a parse error, or more than one call → Gemini.
4. **Validate:**
   - **Schema:** known arguments only, the right types, required fields present.
   - **Tool matches the words:** a "note" request can't become `get_weather`.
   - **Meaning:** a reminder time is in the future (`TIMEZONE`, Asia/Kolkata by default), "in N minutes" is positive, the city geocodes, the reminder ID exists.
   - **Grounding:** note text, reminder text and the city must come from what you said, so the model can't invent content.
   - **App and PC actions:** the argument must match your words and be the only one you mentioned. "dark" needs
     "mode" or "theme" ("it's dark outside" never changes the theme); mute vs. unmute, open vs. close, the panel,
     the program and the website must all be said; Notepad text must come from what you said.
5. **Run the tool and reply from a template.** Replies are in English, or in Devanagari Hindi for Hindi/Hinglish input.
   - **Read-only tools** (weather, cricket, lists, time) go to Gemini if the template can't say it well, for example a 5-day forecast or web-search cricket results. The tool result is cached, so Gemini gets it instantly.
   - **Tools that change something** (add a note, add or cancel a reminder) are never re-run by Gemini, so nothing is saved twice.

Every turn logs one line, for example:
`router: {"routed": false, "reason": "check:note_not_in_text", "tool": "add_note", "router_ms": 1531}`.
The latency line gets `router_done` and `route=local:<tool>|gemini`. Replies the router answered show a **⚡ local**
chip in the chat.

**Conversation history**: a local turn is saved like any other message and added to Gemini's context as a normal
user/model text pair, so follow-ups ("actually make it 6 pm") still work through Gemini.

## Results with the base model (honest numbers)

These were measured on a 4-core laptop with the ONNX q4 model, on 12 typical commands in English and Hinglish:

| Prompt variant | Correct tool | Notes |
|---|---|---|
| Tool descriptions + Hinglish keyword hints | 1/12 | Hints made it worse |
| Plain descriptions | 1/12 | |
| Plain descriptions + current time (**used**) | 4/12 | Arguments were still wrong, e.g. "Save a note: buy milk tomorrow" → `add_note("Save milk for sale.")` |

The checks rejected **every** wrong output, so nothing incorrect ran. But with the base model almost every turn
falls back to Gemini, after 0.2–3 s of router time. Google's model card says FunctionGemma is meant to be
**fine-tuned** for your own tools; the fine-tuning kit is in `finetune/functiongemma/`. Keep `ROUTER_ENABLED=0`
until a fine-tuned checkpoint passes `scripts/eval_router.py`.

## Running it

```powershell
# ONNX (not gated, ~800 MB download, no PyTorch needed at run time)
$env:ROUTER_ENABLED = "1"; $env:ROUTER_BACKEND = "onnx"; .\run.ps1

# Original model via transformers: accept the license at https://huggingface.co/google/functiongemma-270m-it,
# create a read token at https://huggingface.co/settings/tokens, put HF_TOKEN=... in .env, then:
$env:ROUTER_ENABLED = "1"; .\run.ps1
```

`/api/health` shows the router's status (`router.status`: off, loading, ready or error). If it fails to load,
every turn uses Gemini.

### App and PC actions with the base model

14 commands ("Turn on dark mode", "Open settings", "Mute your voice", "YouTube kholo", "notepad kholo", …):
**2/14** handled locally ("Switch to light theme", "Open my notes"), 0.2–3.9 s of router time each. The checks
caught every wrong guess, for example "Open settings" → `set_theme(light)` and "Mute your voice" →
`set_mute(false)`. Those turns went to Gemini, which handles all of these commands with the same tools.

Memory: about +0.9 GB of RAM (ONNX q4) or +1.1 GB (transformers, float32).
