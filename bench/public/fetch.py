"""Download the public datasets at pinned revisions into bench/public/data/ (git-ignored).

Usage: python -m bench.public.fetch [tcp|natural_plan|schedbench ...]
"""
from __future__ import annotations

import sys
import urllib.request

from .common import DATA, SOURCES


def fetch(names: list[str] | None = None, force: bool = False) -> None:
    for name in names or list(SOURCES):
        for url, rel in SOURCES[name]:
            dst = DATA / rel
            if dst.exists() and not force:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            print("fetch", url)
            with urllib.request.urlopen(url, timeout=300) as r:  # noqa: S310 (pinned https URLs)
                dst.write_bytes(r.read())


if __name__ == "__main__":
    fetch(sys.argv[1:] or None)
