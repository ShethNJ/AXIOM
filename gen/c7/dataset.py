"""Byte-exact fixture generation and seal verification."""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
from collections.abc import Iterator
from pathlib import Path
from random import Random

from gen.c7.generator import DEV_FAMILIES, FAMILIES, make_case
from gen.c7.protocol import VERSION
from gen.c7.truth import solve

DATA = Path(__file__).resolve().parents[2] / "data" / "c7"
DEV_SEED = "axiom-c7-dev-v1"
COUNTS = {"dev": 30, "heldout": 60}
SEAL = "sealed_manifest.json"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value: dict) -> bytes:
    # Canonical fixture encoding preserves hashes on both Windows and POSIX.
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")


def _load(path: Path) -> dict:
    return json.loads(path.read_bytes())


def _paths(split: str) -> tuple[str, str, str]:
    if split == "dev":
        return "dev/instances", "dev/truth", "dev/manifest.json"
    if split == "heldout":
        return "heldout/instances", "sealed", SEAL
    raise ValueError(f"unknown split: {split}")


def build(split: str, seed: str) -> dict[str, bytes]:
    """Return every fixture and its manifest without changing disk state."""
    if not seed or (split == "heldout" and seed == DEV_SEED):
        raise ValueError("held-out requires its own nonempty seed")
    visible, truth, manifest_file = _paths(split)
    rng = Random(seed)
    families = list(DEV_FAMILIES if split == "dev" else FAMILIES)
    count = COUNTS[split]
    assignments = families * (count // len(families))
    if len(assignments) != count:
        raise ValueError("the split size must be divisible by its family count")
    rng.shuffle(assignments)
    files = {}
    if split == "heldout":
        files["sealed/generator_seed.json"] = _json({"seed": seed})
    for i, family in enumerate(assignments):
        item_id = f"c7-{split}-{i + 1:04d}"
        item, hidden = make_case(rng.getrandbits(128), item_id, family)
        hidden["reference"] = solve(item, hidden)
        if not all(branch["complete"] for branch in hidden["reference"]["branches"]):
            raise ValueError(f"generator contract failed: {family} has an unsolved branch")
        files[f"{visible}/{item_id}.json"] = _json(item)
        files[f"{truth}/{item_id}.json"] = _json(hidden)
    files[manifest_file] = _json({"benchmark": VERSION, "mode": "simulated", "split": split, "count": count,
                                  "seed_commitment_sha256": _sha(seed.encode("utf-8")),
                                  "family_counts": {family: assignments.count(family) for family in families},
                                  "files": {path: _sha(data) for path, data in files.items()}})
    return files


def verify(split: str, root: Path = DATA) -> str:
    """Verify all bytes and the exact inventory. Return the manifest's digest."""
    visible, truth, manifest_file = _paths(split)
    raw = (root / manifest_file).read_bytes()
    manifest = json.loads(raw)
    count = COUNTS[split]
    ids = [f"c7-{split}-{i + 1:04d}.json" for i in range(count)]
    expected = {f"{prefix}/{name}" for prefix in (visible, truth) for name in ids}
    if split == "heldout":
        expected.add("sealed/generator_seed.json")
    actual = {p.relative_to(root).as_posix() for prefix in (visible, truth)
              for p in (root / prefix).rglob("*") if p.is_file()}
    if (manifest["benchmark"], manifest["split"], manifest["count"]) != (VERSION, split, count):
        raise ValueError("manifest metadata mismatch")
    if set(manifest["files"]) != expected or actual != expected:
        raise ValueError("fixture inventory differs from the manifest or required split")
    for path, digest in manifest["files"].items():
        if _sha((root / path).read_bytes()) != digest:
            raise ValueError(f"fixture digest mismatch: {path}")
    seed = DEV_SEED if split == "dev" else _load(root / "sealed/generator_seed.json")["seed"]
    if _sha(seed.encode("utf-8")) != manifest["seed_commitment_sha256"]:
        raise ValueError("seed commitment mismatch")
    return _sha(raw)


def cases(split: str, root: Path = DATA) -> Iterator[tuple[dict, dict]]:
    """Read controller inputs after verification. Never pass the second value to agents."""
    visible, truth, _ = _paths(split)
    for path in sorted((root / visible).glob("c7-*.json")):
        yield _load(path), _load(root / truth / path.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=tuple(COUNTS))
    parser.add_argument("--output", type=Path, default=DATA)
    parser.add_argument("--verify", action="store_true")
    seeds = parser.add_mutually_exclusive_group()
    seeds.add_argument("--new-heldout-seed", action="store_true", help="create a new seal in a new fixture tree")
    seeds.add_argument("--seed-file", type=Path, help="use a sealed generator_seed.json to reproduce bytes")
    args = parser.parse_args()
    if not args.verify:
        if args.split == "dev":
            if args.new_heldout_seed or args.seed_file:
                parser.error("dev uses its public fixed seed")
            seed = DEV_SEED
        elif args.new_heldout_seed:
            seed = secrets.token_hex(32)
        elif args.seed_file:
            seed = _load(args.seed_file)["seed"]
        else:
            parser.error("held-out generation needs --new-heldout-seed or --seed-file")
        files = build(args.split, seed)
        for path, content in files.items():
            target = args.output / path
            if target.exists() and target.read_bytes() != content:
                raise SystemExit(f"refusing to overwrite frozen fixture: {path}")
        for path, content in files.items():
            target = args.output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(content)
    digest = verify(args.split, args.output)
    print(f"C7 {args.split}: verified {COUNTS[args.split]} simulated workflows, manifest sha256={digest}")


if __name__ == "__main__":
    main()
