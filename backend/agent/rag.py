"""Local hybrid RAG over the user's personal documents.

* Loaders: PDF, DOCX, TXT, MD, CSV, JSON
* Chunking: page- and heading-aware, ~900 chars with overlap; every chunk keeps
  {source, page, heading} so answers can show a citation chip ("about-me.md p.2")
* Retrieval: dense (multilingual-e5-small, runs on CPU, understands Hindi + English)
             + BM25 keyword search, merged with Reciprocal Rank Fusion
* Optional cross-encoder reranker (RERANKER=1) for document queries only
* Storage: plain numpy + json files in data/index (no vector DB server needed)
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Callable

import numpy as np

from backend.core.config import settings

log = logging.getLogger("rag")
SUPPORTED = {".pdf", ".docx", ".txt", ".md", ".csv", ".json"}
_TOKEN = re.compile(r"[\wऀ-ॿ]+", re.UNICODE)
INDEX_VERSION = "2"  # bump when chunk format changes -> index is rebuilt
_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


# ---------------------------------------------------------------------------
# loading + chunking
# ---------------------------------------------------------------------------
def load_pages(path: Path) -> list[tuple[int | None, str]]:
    """[(page_number or None, text)] - PDFs keep their page numbers."""
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(reader.pages)]
    return [(None, load_text(path))]


def _looks_like_heading(line: str) -> bool:
    """Heuristic for PDF/DOCX headings: short line, no final punctuation, Title/UPPER case or numbered."""
    t = line.strip()
    if not (3 <= len(t) <= 80) or t[-1] in ".,;:!?।" or len(t.split()) > 10 or ":" in t or "|" in t:
        return False  # "Name: Asha Rao" / table rows are not headings
    if re.match(r"^(\d+(\.\d+)*|[IVX]+)[.)]?\s+[A-Za-z]", t):
        return True
    letters = [c for c in t if c.isalpha()]
    if len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        return True
    words = [w for w in t.split() if w[:1].isalpha()]
    return len(words) >= 2 and sum(w[0].isupper() for w in words) / len(words) >= 0.8


def split_sections(text: str, markdown: bool) -> list[tuple[str, str]]:
    """Split text into [(heading, body)] sections."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        m = _MD_HEADING.match(line) if markdown else None
        if m or (not markdown and line.strip() and _looks_like_heading(line)):
            sections.append(((m.group(1) if m else line).strip(), []))
        else:
            sections[-1][1].append(line)
    return [(h, "\n".join(b).strip()) for h, b in sections if h or "\n".join(b).strip()]


def chunk_document(path: Path, size: int, overlap: int) -> list[dict]:
    """Chunks never cross a page; each carries its page number and nearest heading."""
    md = path.suffix.lower() in {".md", ".txt"}
    out: list[dict] = []
    heading = ""
    for page, text in load_pages(path):
        for h, body in split_sections(text, markdown=md):
            heading = h or heading
            if not body:
                continue
            for piece in chunk_text(body, size, overlap):
                out.append({"source": path.name, "page": page, "heading": heading, "text": piece})
    return out


def _search_text(c: dict) -> str:
    h = c.get("heading") or ""
    return f"{h}: {c['text']}" if h else c["text"]


def load_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join((p.extract_text() or "") for p in reader.pages)
    if ext == ".docx":
        import docx

        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="ignore")


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        if len(p) > size:  # split very long paragraphs by sentence
            sents = re.split(r"(?<=[.!?।])\s+", p)
        else:
            sents = [p]
        for s in sents:
            while len(s) > size:  # pathological: no sentence breaks
                chunks.append(s[:size])
                s = s[size - overlap:]
            if len(cur) + len(s) + 1 <= size:
                cur = f"{cur}\n{s}" if cur else s
            else:
                if cur:
                    chunks.append(cur)
                tail = cur[-overlap:] if overlap and cur else ""
                cur = f"{tail} {s}".strip() if tail else s
    if cur:
        chunks.append(cur)
    return chunks


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


# ---------------------------------------------------------------------------
# BM25
# ---------------------------------------------------------------------------
class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(d) for d in docs]
        self.lens = np.array([len(d) for d in docs], dtype=np.float32)
        self.avg = float(self.lens.mean()) if len(docs) else 0.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(len(self.docs), dtype=np.float32)
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in query:
                if t not in d:
                    continue
                tf = d[t]
                denom = tf + self.k1 * (1 - self.b + self.b * self.lens[i] / (self.avg or 1))
                s += self.idf.get(t, 0.0) * tf * (self.k1 + 1) / denom
            out[i] = s
        return out


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------
class RAG:
    def __init__(self, docs_dir: Path, index_dir: Path,
                 embedder: Callable[[list[str], bool], np.ndarray] | None = None) -> None:
        self.docs_dir = docs_dir
        self.index_dir = index_dir
        self._embedder = embedder
        self._model = None
        self._lock = threading.RLock()
        self.chunks: list[dict] = []       # {"source", "text"}
        self.vectors = np.zeros((0, 0), dtype=np.float32)
        self.manifest: dict[str, str] = {}  # filename -> sha1
        self.bm25: BM25 | None = None
        self._reranker = None
        self._load_index()

    # -- embeddings -----------------------------------------------------
    def embed(self, texts: list[str], is_query: bool) -> np.ndarray:
        if self._embedder is not None:
            return self._embedder(texts, is_query)
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(settings.embed_model, device="cpu")
        prefix = "query: " if is_query else "passage: "  # e5 convention
        vecs = self._model.encode([prefix + t for t in texts], batch_size=16,
                                  normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)

    # -- persistence ----------------------------------------------------
    def _paths(self):
        return (self.index_dir / "chunks.json", self.index_dir / "vectors.npy", self.index_dir / "manifest.json")

    def _load_index(self) -> None:
        cp, vp, mp = self._paths()
        ver = self.index_dir / "version.txt"
        if cp.exists() and (not ver.exists() or ver.read_text().strip() != INDEX_VERSION):
            log.info("index format changed -> re-indexing documents")
            for f in (cp, vp, mp):
                f.unlink(missing_ok=True)
        if cp.exists() and vp.exists() and mp.exists():
            try:
                self.chunks = json.loads(cp.read_text(encoding="utf-8"))
                self.vectors = np.load(vp)
                self.manifest = json.loads(mp.read_text(encoding="utf-8"))
                if len(self.chunks) != len(self.vectors):
                    raise ValueError("index mismatch")
            except Exception as e:  # noqa: BLE001
                log.warning("index corrupt (%s) — rebuilding", e)
                self.chunks, self.vectors, self.manifest = [], np.zeros((0, 0), np.float32), {}
        self._rebuild_bm25()

    def _save(self) -> None:
        cp, vp, mp = self._paths()
        cp.write_text(json.dumps(self.chunks, ensure_ascii=False), encoding="utf-8")
        np.save(vp, self.vectors)
        mp.write_text(json.dumps(self.manifest, indent=1), encoding="utf-8")
        (self.index_dir / "version.txt").write_text(INDEX_VERSION)

    def _rebuild_bm25(self) -> None:
        self.bm25 = BM25([tokenize(_search_text(c)) for c in self.chunks]) if self.chunks else None

    # -- mutations ------------------------------------------------------
    def _remove_source(self, name: str) -> None:
        keep = [i for i, c in enumerate(self.chunks) if c["source"] != name]
        self.chunks = [self.chunks[i] for i in keep]
        self.vectors = self.vectors[keep] if len(self.vectors) else self.vectors
        self.manifest.pop(name, None)

    def add_file(self, path: Path) -> int:
        name = path.name
        digest = hashlib.sha1(path.read_bytes()).hexdigest()
        with self._lock:
            if self.manifest.get(name) == digest:
                return 0
            pieces = chunk_document(path, settings.chunk_chars, settings.chunk_overlap)
            self._remove_source(name)
            if pieces:
                vecs = self.embed([_search_text(c) for c in pieces], is_query=False)
                self.vectors = vecs if self.vectors.size == 0 else np.vstack([self.vectors, vecs])
                self.chunks.extend(pieces)
            self.manifest[name] = digest
            self._rebuild_bm25()
            self._save()
            log.info("indexed %s: %d chunks", name, len(pieces))
            return len(pieces)

    def remove_file(self, name: str) -> bool:
        with self._lock:
            existed = name in self.manifest
            self._remove_source(name)
            self._rebuild_bm25()
            self._save()
        p = self.docs_dir / name
        if p.exists():
            p.unlink()
            existed = True
        return existed

    def sync_folder(self) -> None:
        """Index new/changed files in docs_dir and drop deleted ones."""
        present = {p.name: p for p in self.docs_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in SUPPORTED}
        for name in list(self.manifest):
            if name not in present:
                with self._lock:
                    self._remove_source(name)
        for p in present.values():
            try:
                self.add_file(p)
            except Exception:  # noqa: BLE001
                log.exception("failed to index %s", p)
        with self._lock:
            self._rebuild_bm25()
            self._save()

    def list_files(self) -> list[dict]:
        counts = Counter(c["source"] for c in self.chunks)
        return [{"name": n, "chunks": counts.get(n, 0)} for n in sorted(self.manifest)]

    # -- search ---------------------------------------------------------
    def _rerank(self, query: str, hits: list[dict], top_k: int) -> list[dict]:
        try:
            if self._reranker is None:
                from sentence_transformers import CrossEncoder

                self._reranker = CrossEncoder(settings.reranker_model, device="cpu", max_length=384)
            scores = self._reranker.predict([(query, _search_text(h)) for h in hits])
            for h, sc in zip(hits, scores):
                h["rerank"] = float(sc)
            return sorted(hits, key=lambda h: -h["rerank"])[:top_k]
        except Exception:  # noqa: BLE001
            log.exception("reranker failed; using fused ranking")
            return hits[:top_k]

    def search(self, query: str, top_k: int = 4, rrf_k: int = 60, rerank: bool | None = None) -> list[dict]:
        rerank = settings.reranker_enabled if rerank is None else rerank
        hits = self._search(query, max(top_k, 12) if rerank else top_k, rrf_k)
        return self._rerank(query, hits, top_k) if rerank and len(hits) > 1 else hits[:top_k]

    def _search(self, query: str, top_k: int, rrf_k: int) -> list[dict]:
        with self._lock:
            if not self.chunks:
                return []
            n = len(self.chunks)
            qv = self.embed([query], is_query=True)[0]
            dense = self.vectors @ qv
            sparse = self.bm25.scores(tokenize(query)) if self.bm25 else np.zeros(n)
            fused = np.zeros(n, dtype=np.float32)
            for scores, weight in ((dense, 1.0), (sparse, 1.0)):
                order = np.argsort(-scores)
                for rank, idx in enumerate(order[: min(n, 50)]):
                    if weight and (scores is dense or scores[idx] > 0):
                        fused[idx] += weight / (rrf_k + rank + 1)
            best = np.argsort(-fused)[:top_k]
            return [{**self.chunks[i], "score": float(fused[i]), "dense": float(dense[i])}
                    for i in best if fused[i] > 0]


rag = RAG(settings.docs_dir, settings.index_dir)
