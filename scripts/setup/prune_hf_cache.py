"""Delete Hugging Face cache blobs that no snapshot links to (used by the Dockerfile to slim the image).

    python scripts/setup/prune_hf_cache.py /models/hf/hub
"""
import os
import sys
from pathlib import Path


def main(hub: Path) -> None:
    used = {Path(os.path.realpath(p)) for p in hub.rglob("*") if p.is_symlink()}
    freed = 0
    for blob in hub.rglob("blobs/**/*"):
        if blob.is_file() and not blob.is_symlink() and blob.resolve() not in used:
            freed += blob.stat().st_size
            blob.unlink()
    print(f"pruned {freed / 1e6:.0f} MB of unreferenced blobs")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/models/hf/hub"))
