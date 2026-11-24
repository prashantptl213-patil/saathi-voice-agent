"""Optional persistence to a Google Cloud Storage bucket (STORAGE_BACKEND=gcs).

Cloud Run containers lose their disk when they stop (scale to zero). With STORAGE_BACKEND=gcs:

* on start, `python -m app.persist restore` (run by the Docker entrypoint) downloads the SQLite DB, your
  documents and the search index from gs://GCS_BUCKET/GCS_PREFIX/ into the local data folders;
* while running, `sync_loop()` uploads files that changed every PERSIST_INTERVAL_S seconds (only changed ones,
  so it costs a few cheap API calls); the DB is copied with SQLite's backup API so the upload is never half-written;
* on shutdown, one last sync runs.

Only one instance must write (Cloud Run --max-instances 1). Uses the Cloud Storage JSON API with the service
account token from the metadata server; no extra Python packages.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from backend.core.config import settings

log = logging.getLogger("persist")
API = "https://storage.googleapis.com/storage/v1"
UPLOAD = "https://storage.googleapis.com/upload/storage/v1"
META_TOKEN = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
# written only after a successful restore: if the restore failed, syncing an empty disk would wipe the bucket
RESTORED_MARK = Path(tempfile.gettempdir()) / "saathi-restored"


def enabled() -> bool:
    return settings.storage_backend == "gcs" and bool(settings.gcs_bucket)


# ---------------------------------------------------------------------------
# tiny GCS client
# ---------------------------------------------------------------------------
class GCS:
    def __init__(self, bucket: str, client: httpx.Client | None = None) -> None:
        self.bucket = bucket
        self.http = client or httpx.Client(timeout=60)
        self._token: tuple[str, float] | None = None

    def _auth(self) -> dict[str, str]:
        if not self._token or self._token[1] < time.time() + 60:
            r = self.http.get(META_TOKEN, headers={"Metadata-Flavor": "Google"}, timeout=5)
            r.raise_for_status()
            j = r.json()
            self._token = (j["access_token"], time.time() + int(j.get("expires_in", 300)))
        return {"Authorization": f"Bearer {self._token[0]}"}

    def list(self, prefix: str) -> list[str]:
        names, page = [], None
        while True:
            params = {"prefix": prefix, "fields": "items(name),nextPageToken"}
            if page:
                params["pageToken"] = page
            r = self.http.get(f"{API}/b/{self.bucket}/o", params=params, headers=self._auth())
            r.raise_for_status()
            j = r.json()
            names += [i["name"] for i in j.get("items", [])]
            page = j.get("nextPageToken")
            if not page:
                return names

    def download(self, name: str) -> bytes:
        r = self.http.get(f"{API}/b/{self.bucket}/o/{quote(name, safe='')}", params={"alt": "media"},
                          headers=self._auth())
        r.raise_for_status()
        return r.content

    def upload(self, name: str, data: bytes) -> None:
        r = self.http.post(f"{UPLOAD}/b/{self.bucket}/o", params={"uploadType": "media", "name": name},
                           content=data, headers={**self._auth(), "Content-Type": "application/octet-stream"})
        r.raise_for_status()

    def delete(self, name: str) -> None:
        r = self.http.delete(f"{API}/b/{self.bucket}/o/{quote(name, safe='')}", headers=self._auth())
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()


# ---------------------------------------------------------------------------
# what gets persisted
# ---------------------------------------------------------------------------
def _targets() -> dict[str, Path]:
    """Remote key prefix -> local folder/file."""
    return {"db/assistant.db": settings.db_path, "docs/": settings.docs_dir, "index/": settings.index_dir}


def _local_files() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for key, p in _targets().items():
        if key.endswith("/"):
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and not f.name.endswith((".tmp", "-journal", "-wal", "-shm")):
                        out[key + f.relative_to(p).as_posix()] = f
        elif p.is_file():
            out[key] = p
    return out


def _db_snapshot(path: Path) -> bytes:
    """Consistent copy of a live SQLite DB."""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "snap.db"
        src = sqlite3.connect(path)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return tmp.read_bytes()


class Syncer:
    def __init__(self, gcs: GCS, prefix: str) -> None:
        self.gcs, self.prefix = gcs, prefix.strip("/") + "/" if prefix.strip("/") else ""
        self._seen: dict[str, tuple[float, int]] = {}  # key -> (mtime, size) last uploaded/restored
        self._remote: set[str] = set()

    def restore(self) -> int:
        """Download everything under the prefix. Called once before the app opens the DB."""
        n = 0
        targets = _targets()
        for name in self.gcs.list(self.prefix):
            key = name[len(self.prefix):]
            dest = None
            for k, p in targets.items():
                if k.endswith("/") and key.startswith(k):
                    dest = p / key[len(k):]
                elif key == k:
                    dest = p
            if dest is None or ".." in Path(key).parts:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(self.gcs.download(name))
            st = dest.stat()
            self._seen[key] = (st.st_mtime, st.st_size)
            self._remote.add(key)
            n += 1
        return n

    def sync(self) -> int:
        """Upload changed files and delete remote files that were removed locally. Returns #changes."""
        changes = 0
        local = _local_files()
        for key, f in local.items():
            try:
                st = f.stat()
            except FileNotFoundError:
                continue
            sig = (st.st_mtime, st.st_size)
            if self._seen.get(key) == sig and key in self._remote:
                continue
            data = _db_snapshot(f) if key.startswith("db/") else f.read_bytes()
            self.gcs.upload(self.prefix + key, data)
            self._seen[key] = sig
            self._remote.add(key)
            changes += 1
        for key in sorted(self._remote - set(local)):
            self.gcs.delete(self.prefix + key)
            self._remote.discard(key)
            self._seen.pop(key, None)
            changes += 1
        return changes


_syncer: Syncer | None = None


def get_syncer() -> Syncer:
    global _syncer
    if _syncer is None:
        _syncer = Syncer(GCS(settings.gcs_bucket), settings.gcs_prefix)
    return _syncer


async def sync_loop() -> None:
    if not RESTORED_MARK.exists():
        log.error("bucket restore did not succeed - NOT syncing, to protect the saved data. Restart the service.")
        return
    s = get_syncer()
    # remember what restore() brought down, so the first loop doesn't re-upload everything
    if not s._remote:
        try:
            s._remote = {n[len(s.prefix):] for n in await asyncio.to_thread(s.gcs.list, s.prefix)}
        except Exception:  # noqa: BLE001
            log.exception("could not list bucket")
    while True:
        await asyncio.sleep(settings.persist_interval_s)
        try:
            n = await asyncio.to_thread(s.sync)
            if n:
                log.info("synced %d file(s) to gs://%s/%s", n, settings.gcs_bucket, s.prefix)
        except Exception:  # noqa: BLE001
            log.exception("sync to bucket failed (will retry)")


def final_sync() -> None:
    if not RESTORED_MARK.exists():
        return
    try:
        n = get_syncer().sync()
        log.info("final sync: %d file(s)", n)
    except Exception:  # noqa: BLE001
        log.exception("final sync failed")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-5s %(name)s: %(message)s")
    if len(sys.argv) > 1 and sys.argv[1] == "restore":
        if not enabled():
            log.info("STORAGE_BACKEND=%s - nothing to restore", settings.storage_backend)
            return
        try:
            RESTORED_MARK.unlink(missing_ok=True)
            n = get_syncer().restore()
            RESTORED_MARK.write_text(str(n))
            log.info("restored %d file(s) from gs://%s/%s", n, settings.gcs_bucket, settings.gcs_prefix)
        except Exception:  # noqa: BLE001
            # start anyway (empty data) rather than crash-looping; the error is in the logs
            log.exception("restore failed - starting with empty data")


if __name__ == "__main__":
    main()
