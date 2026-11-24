# Voice actions (FunctionGemma)

An optional, on-device layer that turns simple spoken commands into **checked actions** without calling Gemini.
Examples: "switch to dark mode", "scroll down", "fill the email field with x@y.com", "click save",
"search for rent", "note karo doodh lana hai", "YouTube kholo". It's off by default
(`ENABLE_FUNCTION_ACTIONS=0`). Anything it isn't sure about goes to Gemini, unchanged.

```
transcript ─► waiting for yes/no? ─► answering our question? ─► pre-check ─► FunctionGemma ─► parse
           ─► validate (schema, allowlist, "did you say it?", rate limit) ─► confirmation gate
           ─► executor: browser │ server tool │ your PC │ Gemini with the page text ─► short spoken reply
     └── no call, a failed check, escalate_to_cloud_model ──────────────────────────► Gemini (unchanged)
```

| Part | File |
|---|---|
| Action registry: the single list of actions (schema, risk, platforms, executor, cue words) | `backend/actions/registry.py` |
| Model client: `onnx`, `transformers`, `vllm`, `ollama` behind one interface | `backend/actions/model_client.py` |
| Output parser (never raises) | `backend/actions/parser.py` |
| Validator and rate limit | `backend/actions/validator.py` |
| Confirmation gate and follow-up questions | `backend/actions/gate.py` |
| Engine (prompt, pre-check, decide) and per-session layer (gate, executor, replies) | `backend/actions/engine.py`, `backend/actions/layer.py` |
| Reply templates (English and Hindi) | `backend/actions/replies.py` |
| Web executor and element lookup | `frontend/js/actions/executor.js`, `frontend/js/actions/lookup.js` |
| Training data and evaluation | `scripts/finetune/generate_dataset.py`, `scripts/eval/eval_actions.py` |

## The actions

**The 30 web actions:**

| Group | Actions |
|---|---|
| Navigation | `open_page(page_name)`, `open_url(url)`, `go_back()`, `go_forward()`, `refresh_page()`, `switch_tab(tab_name)` |
| Interaction | `click_element(label)`, `fill_field(field_name, value)`, `clear_field(field_name)`, `select_option(field_name, option)`, `toggle_checkbox(field_name, state: on\|off)`, `scroll(direction: up\|down, amount: small\|medium\|large\|top\|bottom)`, `scroll_to_section(section_name)`, `submit_form(form_name)` **needs a yes** |
| Search | `search(query)`, `filter_results(field, value)`, `sort_results(field, order: asc\|desc)`, `clear_filters()`, `open_result(index)` |
| Page | `read_page_aloud()`, `summarize_page()` (Gemini writes the summary), `zoom(level: 50–200)` |
| Settings | `set_theme(mode: light\|dark\|system)`, `set_language(language: english\|hindi\|auto)`, `set_font_size(size: small\|medium\|large)` |
| Agent control | `confirm_action()`, `cancel_action()`, `undo_last_action()`, `get_help(topic)`, `escalate_to_cloud_model(query)` |

**Saathi's own:** `open_panel`, `new_chat`, `set_mute`, `voice_mode`. **On your own Windows PC only:** `open_app`,
`write_in_notepad` (see `DESKTOP_ACTIONS`). **Personal data and live info** (run on the server, as before):
`add_note`, `list_notes`, `add_reminder`, `list_reminders`, `cancel_reminder`, `get_current_datetime`,
`get_weather`, `get_cricket_scores`.

On Saathi's page, "search" searches your chats, "results" are the chat list, "read this page" reads the latest
messages, and pages/tabs are the side panels. A web page can only act on itself: it can't switch your browser's
tabs or control other websites (`open_url` opens a new tab).

## How a turn is decided

1. **Waiting for an answer?** If an action is waiting for confirmation, "yes / haan / ok" runs it and
   "no / nahi / cancel" drops it. This uses plain word rules, not the model. A pending action expires after 15 s.
   If Saathi asked a question ("Which one?", "What should I type?"), the next answer fills it in.
2. **Pre-check (about 0 ms).** The model is skipped when no action's cue words were said, when the request
   mentions documents, news or the web, asks for reasoning ("why", "explain"), has several steps ("and then"), or
   is longer than `ACTIONS_MAX_WORDS`.
3. **FunctionGemma** gets the actions as declarations, rendered by its **own chat template** after the required
   line *"You are a model that can do function calling with the following functions"*. The current time follows
   your words. Decoding is greedy; the fixed part of the prompt is computed once and cached.
4. **Parse** `<start_function_call>call:name{key:<escape>text<escape>}<end_function_call>`. Malformed output,
   no call, several calls, or `escalate_to_cloud_model` → Gemini.
5. **Validate**
   - the action exists and is offered; its cue words were said ("dark" alone isn't a theme command);
   - arguments match the schema: types, enums, ranges (zoom 50–200), required fields;
   - `open_url` only for domains on `ACTIONS_URL_ALLOWLIST`, http(s) only;
   - values come from your words (a label, a field value, a note), so the model can't invent content;
     mute vs. unmute, up vs. down, on vs. off, the zoom level and the result number must all match what you said;
   - the same action can't repeat more than 3 times in 10 s, or more than 30 actions a minute;
   - a missing value turns into a question ("fill the email field" → "What should I type?").
6. **Confirmation gate.** `submit_form` (and anything in `ACTIONS_CONFIRM`) waits for a spoken yes.
7. **Execute.**
   - Browser actions go over the existing WebSocket. The server sends
     `{"type":"ui_action","id":"a3","name":"fill_field","args":{…}}` and the page answers
     `{"type":"action_result","id":"a3","status":"ok|error|ambiguous|not_found"}` within `ACTIONS_RESULT_TIMEOUT_S`.
   - The executor finds elements by the label you said: aria-label, `<label>`, placeholder, name or id, then
     visible text, with fuzzy matching. Several close matches → "I found “Save draft” and “Save and send”. Which
     one?". It never runs `eval` or injects scripts; it only clicks, types, scrolls and toggles.
   - Undo works for theme, language, text size, zoom, field values, selects, checkboxes, scroll and search.
8. **Reply** from a short template, in English or Devanagari Hindi. Typed values are never read out.

**Logging.** One `actions:` line per turn: the action, arguments, the reason, model and total time. Transcripts
and typed values are logged only as their length unless `ACTIONS_LOG_PII=1`. No audio is logged.

## Running it

```powershell
# ONNX (default: not gated, ~800 MB download on first start, no PyTorch needed at run time)
$env:ENABLE_FUNCTION_ACTIONS = "1"; .\run.ps1

# Original or fine-tuned model via transformers (the google/ model is gated: accept the license at
# https://huggingface.co/google/functiongemma-270m-it and put HF_TOKEN=... in .env)
$env:ENABLE_FUNCTION_ACTIONS = "1"; $env:ACTIONS_BACKEND = "transformers"; $env:ACTIONS_MODEL = "path\to\checkpoint"; .\run.ps1

# A model server you already run
$env:ACTIONS_BACKEND = "vllm";   $env:ACTIONS_ENDPOINT = "http://127.0.0.1:8001"     # vllm serve google/functiongemma-270m-it --port 8001
$env:ACTIONS_BACKEND = "ollama"; $env:ACTIONS_ENDPOINT = "http://127.0.0.1:11434"; $env:ACTIONS_ENDPOINT_MODEL = "<your gguf model>"
```

`/api/health` shows `actions.status` (off, loading, ready or error). If loading fails, every turn uses Gemini.
Memory: about +0.9 GB of RAM (ONNX q4) or +1.1 GB (transformers, float32). The vLLM and Ollama clients are
tested against mocked servers only. Google publishes no official Ollama model for FunctionGemma; community GGUF
conversions exist.

## Adding an action

1. **Registry** (`backend/actions/registry.py`): add an `Action(...)` with a clear description (the model reads it),
   its parameters (`_s(...)` for text the user says, `_enum(...)` for fixed choices), `risk`, and `cue` (a regex
   of words that must be said).
2. **Handler** (`frontend/js/actions/executor.js`): add one function to `HANDLERS` that returns
   `{status: "ok"}` (or `not_found` / `ambiguous` / `error`), and call `remember(name, revert)` if it can be undone.
3. Optional: a reply template in `backend/actions/replies.py` (`WEB` dict), a meaning check in
   `backend/actions/validator.py` (`UI_CHECKS`), and templates in `scripts/finetune/generate_dataset.py` so the fine-tuned
   model learns it. `tests/test_dataset.py` fails until the new action has training examples.

A server-side action instead uses `executor=SERVER` and a Python tool in `backend/tools/`.

## Accuracy without fine-tuning

Base model (ONNX q4) on the 273 held-out commands from `scripts/finetune/generate_dataset.py` (English, Hinglish, filler
words and speech-recognition errors), all 44 actions offered, on a 4-core laptop:

| Measure | Base model |
|---|---|
| Right action | 13.9% |
| Right action and arguments | 9.5% |
| Invalid output (malformed, unknown action, bad arguments) | 17.9% |
| Real action taken when it should have gone to Gemini | 0% (it mostly answers with no call) |
| Wrong calls that would still pass the checks | **0** |
| Latency p50 / p90 | 465 ms / 3.2 s |

So without fine-tuning almost every command falls back to Gemini, after up to ~3 s, but nothing wrong runs.
Keep `ENABLE_FUNCTION_ACTIONS=0` until a fine-tuned model does clearly better on the same test set.

## Fine-tuning

Google's model card says FunctionGemma is meant to be fine-tuned for your own functions, and reports Mobile
Actions accuracy going from 58% (base) to 85% (fine-tuned). Follow the official guide:

- Guide: https://gemma.ai/models/functiongemma/fine-tuning/
- Its notebook: https://colab.research.google.com/github/google-gemma/docs/blob/main/docs/notebooks/functiongemma-fine-tuning.ipynb
- A larger worked example, the Mobile Actions recipe, is linked from the model card
  (https://gemma.ai/models/functiongemma/model-card/), with its dataset `google/mobile-actions` on Hugging Face.

What's specific to this project:

1. **Make the data:** `python scripts/finetune/generate_dataset.py` writes `data/finetune/train.jsonl` and `test.jsonl`
   (ignored by git). Rows have the guide's `messages` (developer / user / assistant `tool_calls`) and `tools`
   fields; the user turn ends with the same `(Now: …)` line the app adds at run time.
2. **Load it in the guide's notebook** in place of its example dataset, and drop the extra `meta` column:
   `load_dataset("json", data_files={"train": "train.jsonl", "test": "test.jsonl"}).remove_columns("meta")`.
3. **One setting differs from the guide:** it uses `max_length=512`, but the declarations of all actions here
   take about 2,900 tokens, so set `max_length` to about 3,300 (or offer fewer actions with `ACTIONS_ALLOW` and
   regenerate the data). If the GPU runs out of memory, lower `per_device_train_batch_size`.
4. **Use the result:** save it as the guide shows, copy the folder to this PC, and run with
   `ACTIONS_BACKEND=transformers` and `ACTIONS_MODEL=<folder>`.
5. **Compare** with `python scripts/eval/eval_actions.py --backend transformers --model <folder>` against the base
   model's numbers above. Turn `ENABLE_FUNCTION_ACTIONS` on for everyday use only when the fine-tuned model is
   clearly better and `wrong_calls_passing_checks` is 0 or close to it.
