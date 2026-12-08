"""Build a clean local release archive (no publishing): `python -m cpath.release --out <zip>`.

Included: files git tracks or would track (`git ls-files --cached --others --exclude-standard`, so .gitignore'd
paths such as `var/` never ship), minus a hard exclusion list (runtime state, approval credentials, private traces,
held-out answers / sealed data, agent and editor folders, logs, caches). Every included text file is scanned for
credential patterns; any hit aborts the build. The archive carries RELEASE_MANIFEST.json (path, size, SHA-256).
Approval credentials are never shipped: each installation creates its own human token on first use
(`cpath.runtime.human.ensure_token`, 256-bit random, user-only permissions).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_DIRS = {"var", ".git", ".claude", ".codex", ".agents", ".aws", "__pycache__", ".pytest_cache", "node_modules",
                "sealed", "answers", ".venv", "out", "dist"}
EXCLUDE_PATTERNS = [re.compile(p, re.I) for p in (
    r"(^|/)human_token$", r"\.log$", r"(^|/)\.env(\..*)?$", r"\.(pem|key|p12|pfx)$", r"(^|/)answers?[^/]*\.jsonl?$",
    r"^data/c7/heldout/truth/", r"(^|/)heldout[^/]*/truth/", r"credentials?\.json$", r"(^|/)settings\.local\.json$",
    r"^results/v6/[^/]+/agent_state/", r"(^|/)mission\.json$", r"(^|/)ledger[^/]*\.(jsonl|sqlite)$")]
SECRET_PATTERNS = [re.compile(p) for p in (
    r"sk-ant-[A-Za-z0-9_-]{20,}", r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}", r"\bAKIA[0-9A-Z]{16}\b", r"\bghp_[A-Za-z0-9]{30,}",
    r"\bxox[abpr]-[A-Za-z0-9-]{10,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bAIza[0-9A-Za-z_-]{35}\b")]


def excluded(rel: str) -> Optional[str]:
    parts = rel.split("/")
    hit = next((p for p in parts[:-1] if p.lower() in EXCLUDE_DIRS), None)
    if hit:
        return f"directory {hit}/"
    return next((f"pattern {p.pattern}" for p in EXCLUDE_PATTERNS if p.search(rel)), None)


def scan(text: str) -> list[str]:
    return [p.pattern for p in SECRET_PATTERNS if p.search(text)]


def candidates(root: Path = ROOT) -> list[str]:
    r = subprocess.run(["git", "-c", f"safe.directory={root.as_posix()}", "ls-files", "-z", "--cached", "--others",
                        "--exclude-standard"], cwd=root, capture_output=True, check=True)
    return sorted({p for p in r.stdout.decode("utf-8").split("\0") if p and (root / p).is_file()})


def build(out: Path, root: Path = ROOT, files: Optional[Iterable[str]] = None) -> dict:
    chosen, skipped, findings = [], [], []
    for rel in (files if files is not None else candidates(root)):
        why = excluded(rel)
        if why:
            skipped.append({"path": rel, "reason": why})
            continue
        data = (root / rel).read_bytes()
        if b"\0" not in data[:4096]:
            hits = scan(data.decode("utf-8", errors="ignore"))
            if hits:
                findings.append({"path": rel, "patterns": hits})
                continue
        chosen.append((rel, data))
    if findings:
        return {"ok": False, "reason": "credential-like strings found; nothing was written", "findings": findings}
    manifest = {"files": [{"path": rel, "bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for rel, d in chosen],
                "excluded": len(skipped),
                "note": "No approval credential, runtime state, private trace, held-out answer or sealed data is "
                        "included. A fresh human token is generated on first run (var/human_token)."}
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, d in chosen:
            z.writestr(f"criticalpath/{rel}", d)
        z.writestr("criticalpath/RELEASE_MANIFEST.json", json.dumps(manifest, indent=1))
    return {"ok": True, "out": str(out), "files": len(chosen), "excluded": skipped}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    res = build(a.out)
    print(json.dumps({k: (v if k != "excluded" else len(v)) for k, v in res.items()}, indent=1))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
