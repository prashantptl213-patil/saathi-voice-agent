"""Model client: send a rendered FunctionGemma prompt, get the raw output back (special tokens kept).

One interface, swappable backends (ACTIONS_BACKEND):
  onnx          onnx-community/functiongemma-270m-it-ONNX via onnxruntime. Default: no login, no PyTorch.
  transformers  google/functiongemma-270m-it (or your fine-tuned folder) via PyTorch. Gated: needs HF_TOKEN.
  vllm          a running vLLM server (ACTIONS_ENDPOINT, e.g. http://127.0.0.1:8001), OpenAI-style /v1/completions.
  ollama        a running Ollama (ACTIONS_ENDPOINT, e.g. http://127.0.0.1:11434) with a FunctionGemma GGUF model
                (ACTIONS_ENDPOINT_MODEL). Google publishes no official Ollama tag; community GGUFs exist.

Local backends decode greedily, cache the fixed prompt prefix (instructions + action declarations) once, and
stop early when the answer doesn't start with a function call.
"""
from __future__ import annotations

import copy
from typing import Protocol

import numpy as np

from backend.core.config import settings

# generation_config eos ids [1, 50, 106] + the end of the (single) call we accept
STOP_TOKENS = ("<eos>", "<start_function_response>", "<end_of_turn>", "<end_function_call>")
CALL_PREFIX = "<start_function_call>call"


class ModelClient(Protocol):
    name: str
    tokenizer: object            # Hugging Face tokenizer: renders the official chat template

    def load(self) -> None: ...
    def prime(self, prefix_text: str) -> None: ...
    def complete(self, prompt_text: str, max_new_tokens: int) -> str: ...


class _LocalBackend:
    """Shared tokenization / decoding around a token-level generate()."""

    name = "local"

    def _setup_tokens(self) -> None:
        tok = self.tokenizer
        self.stop_ids = {tok.convert_tokens_to_ids(t) for t in STOP_TOKENS} - {None, tok.unk_token_id}
        self.call_prefix = tok(CALL_PREFIX, add_special_tokens=False)["input_ids"]

    def _ids(self, text: str) -> list[int]:
        return self.tokenizer(text, add_special_tokens=False)["input_ids"]

    def prime(self, prefix_text: str) -> None:
        self._prime_ids(self._ids(prefix_text))

    def complete(self, prompt_text: str, max_new_tokens: int) -> str:
        out = self.generate(self._ids(prompt_text), max_new_tokens, self.stop_ids, must_start=self.call_prefix)
        return self.tokenizer.decode(out, skip_special_tokens=False)


class OnnxClient(_LocalBackend):
    """Greedy decoding with an explicit KV cache (onnx-community export: input_ids, attention_mask,
    position_ids, past_key_values.N.key/value -> logits, present.N.key/value)."""

    name = "onnx"

    def load(self) -> None:
        import onnxruntime as ort
        from huggingface_hub import snapshot_download
        from transformers import AutoTokenizer

        f = settings.actions_onnx_file
        path = snapshot_download(settings.actions_onnx_model, allow_patterns=[
            f"onnx/{f}", f"onnx/{f}_data", "tokenizer*", "chat_template.jinja", "config.json", "generation_config.json"])
        self.tokenizer = AutoTokenizer.from_pretrained(path)
        self._setup_tokens()
        so = ort.SessionOptions()
        so.intra_op_num_threads = settings.cpu_threads
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(f"{path}/onnx/{f}", so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name: i for i in self.sess.get_inputs()}
        self.outputs = [o.name for o in self.sess.get_outputs()]
        self.past_names = [n for n in self.inputs if n.startswith("past_key_values.")]
        first = self.inputs[self.past_names[0]]
        self.kv_shape = (1, first.shape[1], 0, first.shape[3])
        self.kv_dtype = np.float16 if "float16" in first.type else np.float32

    def _run(self, ids: list[int], start: int, past: dict) -> tuple[np.ndarray, dict]:
        n = len(ids)
        feed = {"input_ids": np.array([ids], dtype=np.int64),
                "attention_mask": np.ones((1, start + n), np.int64),
                "position_ids": np.arange(start, start + n, dtype=np.int64)[None], **past}
        res = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})
        new_past = {name.replace("present.", "past_key_values."): val for name, val in zip(self.outputs[1:], res[1:])}
        return res[0][0, -1], new_past

    def _empty(self) -> dict:
        return {n: np.zeros(self.kv_shape, self.kv_dtype) for n in self.past_names}

    def _prime_ids(self, prefix: list[int]) -> None:
        _, self.prefix_past = self._run(prefix, 0, self._empty())
        self.prefix = list(prefix)

    def generate(self, ids: list[int], max_new: int, stop: set[int], must_start: list[int] | None = None) -> list[int]:
        p = getattr(self, "prefix", None)
        if p and ids[:len(p)] == p and len(ids) > len(p):
            start, past, todo = len(p), self.prefix_past, ids[len(p):]
        else:
            start, past, todo = 0, self._empty(), ids
        out: list[int] = []
        for _ in range(max_new):
            logits, past = self._run(todo, start, past)
            start += len(todo)
            nxt = int(logits.argmax())
            if nxt in stop or (must_start and len(out) < len(must_start) and nxt != must_start[len(out)]):
                break  # a stop token, or the answer isn't a function call at all
            out.append(nxt)
            todo = [nxt]
        return out


class TransformersClient(_LocalBackend):
    name = "transformers"

    def load(self) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(settings.actions_model)
        self._setup_tokens()
        self.model = AutoModelForCausalLM.from_pretrained(settings.actions_model, dtype=torch.float32)
        self.model.eval()

    def _prime_ids(self, prefix: list[int]) -> None:
        from transformers import DynamicCache

        cache = DynamicCache()
        with self.torch.inference_mode():
            self.model(self.torch.tensor([prefix]), past_key_values=cache, use_cache=True)
        self.prefix, self.prefix_cache = list(prefix), cache

    def generate(self, ids: list[int], max_new: int, stop: set[int], must_start: list[int] | None = None) -> list[int]:
        t = self.torch.tensor([ids])
        kw = {}
        p = getattr(self, "prefix", None)
        if p and ids[:len(p)] == p and len(ids) > len(p):
            kw["past_key_values"] = copy.deepcopy(self.prefix_cache)  # reuse the cached instructions + tools
        with self.torch.inference_mode():
            out = self.model.generate(t, attention_mask=self.torch.ones_like(t), max_new_tokens=max_new,
                                      do_sample=False, eos_token_id=sorted(stop),
                                      pad_token_id=self.tokenizer.pad_token_id or 0, **kw)
        toks = out[0][len(ids):].tolist()
        if must_start and toks[:len(must_start)] != must_start:
            return []
        while toks and toks[-1] in stop:
            toks.pop()
        return toks


class _HttpClient:
    """Prompt rendering stays here (the official chat template from the ungated ONNX repo's tokenizer);
    the server only completes text. Server-side prefix caching is the server's own business."""

    name = "http"

    def __init__(self, transport=None) -> None:
        self.transport = transport   # tests inject an httpx.MockTransport

    def load(self) -> None:
        import httpx
        from huggingface_hub import snapshot_download
        from transformers import AutoTokenizer

        if not settings.actions_endpoint:
            raise ValueError(f"ACTIONS_BACKEND={self.name} needs ACTIONS_ENDPOINT")
        path = snapshot_download(settings.actions_onnx_model, allow_patterns=[
            "tokenizer*", "special_tokens_map.json", "chat_template.jinja", "config.json"])
        self.tokenizer = AutoTokenizer.from_pretrained(path)
        self.http = httpx.Client(base_url=settings.actions_endpoint, timeout=15, transport=self.transport)
        self.model = settings.actions_endpoint_model or settings.actions_model

    def prime(self, prefix_text: str) -> None:
        pass

    @staticmethod
    def _normalize(text: str) -> str:
        # some servers drop special tokens from the text; a bare "call:..." is still a call
        t = (text or "").strip()
        if t.startswith("call:"):
            t = "<start_function_call>" + t
        return t


class VllmClient(_HttpClient):
    name = "vllm"

    def complete(self, prompt_text: str, max_new_tokens: int) -> str:
        r = self.http.post("/v1/completions", json={
            "model": self.model, "prompt": prompt_text, "max_tokens": max_new_tokens, "temperature": 0,
            "stop": list(STOP_TOKENS), "skip_special_tokens": False, "add_special_tokens": False})
        r.raise_for_status()
        return self._normalize(r.json()["choices"][0]["text"])


class OllamaClient(_HttpClient):
    name = "ollama"

    def complete(self, prompt_text: str, max_new_tokens: int) -> str:
        r = self.http.post("/api/generate", json={
            "model": self.model, "prompt": prompt_text, "raw": True, "stream": False,
            "options": {"temperature": 0, "num_predict": max_new_tokens, "stop": list(STOP_TOKENS)}})
        r.raise_for_status()
        return self._normalize(r.json().get("response", ""))


BACKENDS: dict[str, type] = {"onnx": OnnxClient, "transformers": TransformersClient, "vllm": VllmClient,
                             "ollama": OllamaClient}


def make_client(backend: str | None = None) -> ModelClient:
    name = (backend or settings.actions_backend).lower()
    if name not in BACKENDS:
        raise ValueError(f"unknown ACTIONS_BACKEND {name!r} (choose from {', '.join(BACKENDS)})")
    return BACKENDS[name]()
