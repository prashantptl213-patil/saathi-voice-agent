"""Model client backends (no model or server needed: HTTP is mocked)."""
import json

import httpx
import pytest

from backend.actions import model_client as M
from backend.actions.parser import parse


def _client(cls, handler):
    c = cls()
    c.http = httpx.Client(base_url="http://srv", transport=httpx.MockTransport(handler))
    c.model = "functiongemma"
    return c


def test_vllm_request_and_output():
    seen = {}

    def handler(req):
        seen.update(path=req.url.path, body=json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"text": "<start_function_call>call:go_back{}"}]})
    out = _client(M.VllmClient, handler).complete("<bos>PROMPT", 64)
    assert seen["path"] == "/v1/completions"
    b = seen["body"]
    assert b["prompt"] == "<bos>PROMPT" and b["temperature"] == 0 and b["max_tokens"] == 64
    assert b["skip_special_tokens"] is False and b["add_special_tokens"] is False   # keep call tokens, no 2nd BOS
    assert "<end_function_call>" in b["stop"]
    assert parse(out).calls[0].name == "go_back"


def test_ollama_raw_mode_and_stripped_tokens():
    seen = {}

    def handler(req):
        seen.update(path=req.url.path, body=json.loads(req.content))
        return httpx.Response(200, json={"response": "call:scroll{direction:<escape>down<escape>}"})
    out = _client(M.OllamaClient, handler).complete("PROMPT", 32)
    assert seen["path"] == "/api/generate" and seen["body"]["raw"] is True and seen["body"]["stream"] is False
    assert seen["body"]["options"]["temperature"] == 0
    assert parse(out).calls[0].args == {"direction": "down"}     # special token restored


def test_server_error_raises_so_the_turn_goes_to_gemini():
    c = _client(M.VllmClient, lambda req: httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        c.complete("x", 8)


def test_backend_choice(monkeypatch):
    assert isinstance(M.make_client("onnx"), M.OnnxClient)
    assert isinstance(M.make_client("ollama"), M.OllamaClient)
    with pytest.raises(ValueError):
        M.make_client("gpt")
    monkeypatch.setattr(M.settings, "actions_endpoint", "")
    with pytest.raises(ValueError, match="ACTIONS_ENDPOINT"):
        M.VllmClient().load()
