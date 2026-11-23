"""Tiny tool registry: declare a tool once, get a Gemini FunctionDeclaration, a dispatcher
with timeouts and error capture, and an optional per-tool TTL result cache."""
from __future__ import annotations

import asyncio
import copy
import inspect
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

log = logging.getLogger("tools")

MAX_RESULT_CHARS = 4000


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, dict]  # name -> {"type": "string|integer|number|boolean", "description": ..., "enum": [...]}
    required: list[str]
    fn: Callable[..., Any | Awaitable[Any]]
    cache_ttl: Callable[[], float] | float | None = None


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}

    def register(self, description: str, params: dict[str, dict] | None = None,
                 required: list[str] | None = None, name: str | None = None,
                 cache_ttl: Callable[[], float] | float | None = None):
        def deco(fn):
            tool = Tool(name or fn.__name__, description.strip(), params or {}, required or [], fn, cache_ttl)
            self.tools[tool.name] = tool
            return fn
        return deco

    # -- Gemini schema ------------------------------------------------
    def gemini_tools(self):
        from google.genai import types

        decls = []
        for t in self.tools.values():
            props = {}
            for pname, spec in t.params.items():
                kw = {"type": spec.get("type", "string").upper(), "description": spec.get("description", "")}
                if "enum" in spec:
                    kw["enum"] = spec["enum"]
                props[pname] = types.Schema(**kw)
            params = types.Schema(type="OBJECT", properties=props, required=t.required) if props else None
            decls.append(types.FunctionDeclaration(name=t.name, description=t.description, parameters=params))
        return [types.Tool(function_declarations=decls)]

    # -- cache --------------------------------------------------------
    @staticmethod
    def _ttl(tool: Tool) -> float:
        ttl = tool.cache_ttl
        return float(ttl() if callable(ttl) else (ttl or 0))

    def clear_cache(self) -> None:
        self._cache.clear()

    # -- dispatch -----------------------------------------------------
    async def call(self, name: str, args: dict[str, Any]) -> Any:
        tool = self.tools.get(name)
        if tool is None:
            return {"error": f"unknown tool {name}"}
        sig = inspect.signature(tool.fn)
        clean = {k: v for k, v in (args or {}).items() if k in sig.parameters}
        ttl = self._ttl(tool)
        key = (name, json.dumps(clean, sort_keys=True, default=str).lower())
        if ttl > 0:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                log.info("tool %s(%s) -> cache hit", name, clean)
                return copy.deepcopy(hit[1])
        try:
            if inspect.iscoroutinefunction(tool.fn):
                result = await asyncio.wait_for(tool.fn(**clean), timeout=20)
            else:
                result = await asyncio.wait_for(asyncio.to_thread(tool.fn, **clean), timeout=20)
        except asyncio.TimeoutError:
            result = {"error": f"{name} timed out"}
        except Exception as e:  # noqa: BLE001
            log.exception("tool %s failed", name)
            result = {"error": f"{type(e).__name__}: {e}"}
        text = json.dumps(result, ensure_ascii=False, default=str)
        if len(text) > MAX_RESULT_CHARS:
            result = {"truncated": True, "data": text[:MAX_RESULT_CHARS]}
        log.info("tool %s(%s) -> %s", name, clean, text[:200])
        if ttl > 0 and not (isinstance(result, dict) and "error" in result):
            self._cache[key] = (time.monotonic(), copy.deepcopy(result))
        return result


registry = Registry()
