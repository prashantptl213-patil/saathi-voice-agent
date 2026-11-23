"""FunctionGemma output parser.

The model writes calls as (official format, gemma.ai/models/functiongemma/formatting):
    <start_function_call>call:NAME{key:<escape>text<escape>,n:5,flag:true}<end_function_call>
String values are wrapped in the single <escape> token. parse() never raises: malformed output comes back as a
ParseResult with `error` set, so the caller can hand the turn to Gemini.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

ESC = "<escape>"
_CALL_RE = re.compile(r"<start_function_call>\s*call:([A-Za-z_][\w.\-]*)\s*(\{.*?)"
                      r"(?=<end_function_call>|<start_function_response>|<end_of_turn>|<eos>|<start_function_call>|$)",
                      re.S)


class ParseError(ValueError):
    pass


@dataclass
class Call:
    name: str
    args: dict[str, Any]


@dataclass
class ParseResult:
    calls: list[Call] = field(default_factory=list)
    error: str = ""            # "" = ok; otherwise why the output couldn't be read

    @property
    def ok(self) -> bool:
        return not self.error


class _Reader:
    """Recursive-descent reader for {key:<escape>text<escape>,n:5,flag:true,list:[...],obj:{...}}."""

    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def peek(self, tok: str) -> bool:
        self.ws()
        return self.s.startswith(tok, self.i)

    def expect(self, tok: str) -> None:
        if not self.peek(tok):
            raise ParseError(f"expected {tok!r} at {self.i}")
        self.i += len(tok)

    def value(self) -> Any:
        self.ws()
        if self.peek(ESC):
            self.i += len(ESC)
            end = self.s.find(ESC, self.i)
            if end < 0:
                raise ParseError("unterminated string")
            out, self.i = self.s[self.i:end], end + len(ESC)
            return out
        if self.peek("{"):
            return self.obj()
        if self.peek("["):
            self.i += 1
            items = []
            while not self.peek("]"):
                if self.i >= len(self.s):
                    raise ParseError("unterminated list")
                items.append(self.value())
                if self.peek(","):
                    self.i += 1
            self.expect("]")
            return items
        m = re.match(r"[^,}\]]+", self.s[self.i:])
        if not m:
            raise ParseError(f"empty value at {self.i}")
        self.i += m.end()
        tok = m.group(0).strip()
        low = tok.lower()
        if low in ("true", "false"):
            return low == "true"
        if low in ("null", "none"):
            return None
        for conv in (int, float):
            try:
                return conv(tok)
            except ValueError:
                pass
        return tok

    def obj(self) -> dict:
        self.expect("{")
        out: dict[str, Any] = {}
        while not self.peek("}"):
            m = re.match(r"\s*([A-Za-z_][\w\-]*)\s*:", self.s[self.i:])
            if not m:
                raise ParseError(f"expected key at {self.i}")
            self.i += m.end()
            out[m.group(1)] = self.value()
            if self.peek(","):
                self.i += 1
            elif not self.peek("}"):
                raise ParseError(f"expected ',' or '}}' at {self.i}")
        self.expect("}")
        return out


def parse_calls(text: str) -> list[tuple[str, dict]]:
    """All calls in a model output (decoded WITH special tokens). Raises ParseError on malformed arguments."""
    return [(m.group(1), _Reader(m.group(2)).obj()) for m in _CALL_RE.finditer(text or "")]


def parse(text: str) -> ParseResult:
    """Like parse_calls(), but never raises."""
    try:
        return ParseResult([Call(n, a) for n, a in parse_calls(text)])
    except ParseError as e:
        return ParseResult(error=str(e))
    except Exception as e:  # noqa: BLE001  (defensive: any reader bug is a parse failure, not a crash)
        return ParseResult(error=f"{type(e).__name__}: {e}")
