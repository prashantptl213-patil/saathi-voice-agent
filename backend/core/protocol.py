"""Wire protocol helpers shared by the server, scripts and tests.

Binary audio frame (server -> browser), little-endian:
    0  uint32  turn id            (frames of a turn older than the client's current turn are dropped)
    4  uint32  seq                (chunk index within the turn)
    8  uint32  sample rate (Hz)
   12  uint8   kind               (0 reply, 1 filler, 2 reminder, 3 preview/replay)
   13  uint8   flags              (bit0: last chunk of the turn)
   14  uint16  reserved
   16  int16[] mono PCM
"""
from __future__ import annotations

import struct
import time

HEADER = struct.Struct("<IIIBBH")
KIND_REPLY, KIND_FILLER, KIND_REMINDER, KIND_PREVIEW = 0, 1, 2, 3


def pack_audio_frame(turn: int, seq: int, sample_rate: int, pcm16: bytes, kind: int = KIND_REPLY,
                     last: bool = False) -> bytes:
    return HEADER.pack(turn & 0xFFFFFFFF, seq, sample_rate, kind, 1 if last else 0, 0) + pcm16


def unpack_audio_frame(frame: bytes) -> dict:
    turn, seq, sr, kind, flags, _ = HEADER.unpack_from(frame)
    return {"turn": turn, "seq": seq, "sample_rate": sr, "kind": kind, "last": bool(flags & 1),
            "pcm": frame[HEADER.size:]}


# ---------------------------------------------------------------------------
# per-turn latency marks
# ---------------------------------------------------------------------------
STAGES = ("audio_received", "stt_done", "llm_first_token", "first_sentence_ready", "first_tts_done",
          "first_audio_sent", "turn_done")


class TurnTimer:
    """Milliseconds since the server received the turn's audio (or text)."""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.marks: dict[str, int] = {"audio_received": 0}
        self.info: dict[str, object] = {}

    def mark(self, stage: str, once: bool = True) -> None:
        if once and stage in self.marks:
            return
        self.marks[stage] = int((time.perf_counter() - self.t0) * 1000)

    def line(self, turn: int, client: dict | None = None) -> str:
        parts = [f"turn {turn}"]
        for s in STAGES[1:]:
            if s in self.marks:
                parts.append(f"{s}={self.marks[s]}")
        for k, v in (client or {}).items():
            parts.append(f"client.{k}={v}")
        for k, v in self.info.items():
            parts.append(f"{k}={v}")
        return " | ".join(parts)


# ---------------------------------------------------------------------------
# tool chips for the UI
# ---------------------------------------------------------------------------
def tool_label(name: str, args: dict) -> str:
    a = args or {}
    return str(a.get("location") or a.get("query") or a.get("text") or a.get("url") or a.get("site") or a.get("mode")
               or a.get("panel") or a.get("app") or a.get("target") or "")[:40]


def summarize_tool(name: str, args: dict, result) -> dict:
    """Short, UI-friendly summary + citations of a tool result (never the full payload)."""
    out: dict = {"ok": not (isinstance(result, dict) and "error" in result), "summary": "", "citations": []}
    if not isinstance(result, dict):
        out["summary"] = str(result)[:160]
        return out
    if "error" in result:
        out["summary"] = str(result["error"])[:200]
        return out
    if "status" in result:  # a browser action's result (frontend/js/actions/executor.js)
        out["ok"] = result["status"] == "ok"
        out["summary"] = str(result.get("detail") or result["status"])[:160]
        return out
    try:
        if name == "get_weather":
            now = result.get("now", {})
            out["summary"] = f"{result.get('place')}: {now.get('temp_c')}°C, {now.get('condition')} ({result.get('source')})"
        elif name == "get_cricket_scores":
            ms = result.get("matches") or []
            out["summary"] = "; ".join(f"{m.get('match')}: {m.get('status')}" for m in ms[:2]) or \
                f"{len(result.get('results') or [])} web results"
            out["summary"] += f" ({result.get('source')})"
        elif name in ("web_search",):
            rs = result.get("results") or []
            out["summary"] = "; ".join(r.get("title") or "" for r in rs[:3])
            out["citations"] = [{"label": r.get("site") or r.get("source") or "web", "url": r.get("url")}
                                for r in rs[:3] if r.get("url")]
        elif name == "read_webpage":
            out["summary"] = (result.get("text") or "")[:160]
            out["citations"] = [{"label": result.get("url", "")[:40], "url": result.get("url")}]
        elif name == "search_documents":
            rs = result.get("results") or []
            seen, cites = set(), []
            for r in rs:
                key = (r.get("source"), r.get("page"))
                if key in seen:
                    continue
                seen.add(key)
                label = r.get("source") + (f" p.{r['page']}" if r.get("page") else "")
                cites.append({"label": label, "source": r.get("source"), "page": r.get("page"),
                              "heading": r.get("heading")})
            out["citations"] = cites[:4]
            out["summary"] = result.get("note") or f"{len(rs)} passages"
        elif name in ("add_reminder",):
            out["summary"] = f"#{result.get('id')} at {result.get('due')}"
        elif name == "translate":
            out["summary"] = f"{result.get('from')} → {result.get('to')}"
        elif name in ("add_note",):
            out["summary"] = f"note #{result.get('id')} saved"
        elif name in ("list_notes", "list_reminders"):
            items = result.get("notes") or result.get("reminders") or []
            out["summary"] = f"{len(items)} items"
        elif name == "get_current_datetime":
            out["summary"] = result.get("readable", "")
        elif name in ("set_theme", "open_panel", "set_mute", "voice_mode", "new_chat"):
            a = (result.get("ui_action") or {}).get("args") or {}
            out["summary"] = " ".join(f"{k}={v}" for k, v in a.items()) or name.replace("_", " ")
        elif name == "open_website":
            out["summary"] = result.get("url", "")
        elif name in ("open_app", "write_in_notepad"):
            out["summary"] = result.get("name") or result.get("file") or ""
        else:
            out["summary"] = str(result)[:160]
    except Exception:  # noqa: BLE001
        out["summary"] = str(result)[:160]
    return out
