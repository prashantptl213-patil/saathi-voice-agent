"""Download the browser libraries (Silero VAD, onnxruntime-web, a QR code maker) into frontend/vendor/.

    python scripts/setup/fetch_vendor.py          # ~13.8 MB, once (the Dockerfile runs it at build time)

The app then serves them from its own origin instead of the jsdelivr CDN: one less network dependency on mobile,
and the service worker can cache them. Every file is checked against the SHA-256 that jsdelivr publishes.
If static/vendor/ is missing, the page falls back to the CDN automatically.
Standard library only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "frontend" / "vendor"

# Keep these versions in sync with the CDN URLs in frontend/index.html, frontend/js/voice/mic.js and
# frontend/js/actions/qr.js. Files are under /dist/ in the package unless the folder says otherwise.
PACKAGES = {
    "vad": ("@ricky0123/vad-web", "0.0.29", ["bundle.min.js", "vad.worklet.bundle.min.js", "silero_vad_v5.onnx"]),
    "ort": ("onnxruntime-web", "1.22.0", ["ort.wasm.min.js", "ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"]),
    "qr": ("qrcode-generator", "1.4.4", ["qrcode.js"]),   # UPI QR codes on a computer (MIT, 57 KB)
}
PKG_DIR = {"qr": ""}
UA = {"User-Agent": "saathi-fetch-vendor/1.0"}


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def main() -> int:
    total = 0
    for folder, (pkg, ver, files) in PACKAGES.items():
        meta = json.loads(_get(f"https://data.jsdelivr.com/v1/packages/npm/{pkg}@{ver}?structure=flat"))
        hashes = {f["name"]: f["hash"] for f in meta["files"]}
        dest = OUT / folder
        dest.mkdir(parents=True, exist_ok=True)
        for name in files:
            sub = PKG_DIR.get(folder, "/dist")
            want = hashes.get(f"{sub}/{name}")
            if not want:
                print(f"  {pkg}@{ver}{sub}/{name} is not in the package listing", file=sys.stderr)
                return 1
            target = dest / name
            if target.exists() and base64.b64encode(hashlib.sha256(target.read_bytes()).digest()).decode() == want:
                print(f"  ok (cached)  {folder}/{name}")
                total += target.stat().st_size
                continue
            data = _get(f"https://cdn.jsdelivr.net/npm/{pkg}@{ver}{sub}/{name}")
            got = base64.b64encode(hashlib.sha256(data).digest()).decode()
            if got != want:
                print(f"  SHA-256 mismatch for {name}: refusing to save it", file=sys.stderr)
                return 1
            target.write_bytes(data)
            total += len(data)
            print(f"  ok           {folder}/{name} ({len(data) / 1e6:.2f} MB)")
    (OUT / "VERSION").write_text(json.dumps({k: f"{p}@{v}" for k, (p, v, _) in PACKAGES.items()}), encoding="utf-8")
    print(f"static/vendor ready ({total / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
