"""SCHEDBench v2 evaluation (OPT wave): sealed splits, an end-to-end engine row that reads only the text, the
legacy heuristic row, and a separately labelled structure-on-gold diagnostic. Protocol:
bench/public/SCHEDBENCH_V2_PROTOCOL.md.

Splits (families JSPLib and RCPSP-SM of the SCHEDBench v1 release, revision common.SCHEDBENCH_SHA):
- "diagnostic": the 80 items already used (schedbench.eval_ids = harness suite p2 "heldout" =
  bench.cli_models.sched_items). Their results have been observed, so they are diagnostic for the new engine.
- "heldout": a fresh seeded sample, stratified by source-instance family, sampled by source-instance group
  (every rendering of one source instance falls in one split). Sealed in data/schedbench_v2/ before any v2
  engine run on it.
- "dev": everything else (free for development and tuning).
"""
from __future__ import annotations

import collections
import hashlib
import json
import random
import re
from pathlib import Path

from . import schedbench
from .common import DATA, SCHEDBENCH_SHA

V2_DIR = DATA / "schedbench_v2"
MANIFEST = V2_DIR / "splits_v2.json"
SEAL = V2_DIR / "splits_v2.sha256"

SPLIT_SEED = 20261207  # fixed once, before the draw; the draw is never repeated with another seed
HELDOUT_N = {"JSPLib": 120, "RCPSP-SM": 120}
FAMILIES = ("JSPLib", "RCPSP-SM")

# ----------------------------------------------------------------------------- grouping rules
# Rules written from the 262 + 400 source_instance values of the release (see the protocol, section 2):
# JSPLib names are <prefix><digits> (abz5, dmu01, ft06, la01, orb01, swv01, yn1), ta<NN>js (Taillard 1993) or
# tai_j<J>_m<M>_<k> (Da Col & Teppan 2022). RCPSP-SM names are PSPLIB file names j<size><paramset>_<k>.sm.
_JSP_FAMILY = [
    (re.compile(r"^(abz|dmu|ft|la|orb|swv|yn)\d+$"), None),
    (re.compile(r"^ta\d+js$"), "ta"),
    (re.compile(r"^tai_j\d+_m\d+_\d+$"), "tai"),
]
_SM_NAME = re.compile(r"^j(120|30|60|90)(\d+)_(\d+)\.sm$")


def instance_family(source_family: str, source_instance: str) -> str:
    """Stratum of an item: JSPLib -> abz/dmu/ft/la/orb/swv/ta/tai/yn; RCPSP-SM -> j30/j60/j90/j120.
    Fails closed (ValueError) on a name the rule does not cover."""
    if source_family == "JSPLib":
        for rx, name in _JSP_FAMILY:
            m = rx.match(source_instance)
            if m:
                return name or m.group(1)
    elif source_family == "RCPSP-SM":
        m = _SM_NAME.match(source_instance)
        if m:
            return f"j{m.group(1)}"
    raise ValueError(f"no family rule for {source_family}/{source_instance}")


def generator_group(source_family: str, source_instance: str, problem_text: str) -> str:
    """Secondary cluster (sensitivity analysis only): instances drawn by the same generator setting.
    RCPSP-SM: the PSPLIB parameter set (j3013 = j30, parameter set 13; 10 instances each).
    JSPLib: family x size (jobs x machines, read from the text by the JSP parser)."""
    if source_family == "RCPSP-SM":
        m = _SM_NAME.match(source_instance)
        if not m:
            raise ValueError(source_instance)
        return f"j{m.group(1)}-p{m.group(2)}"
    inst = schedbench.parse_jsp(problem_text)
    return f"{instance_family(source_family, source_instance)}-{len(inst['jobs'])}x{len(inst['ops'][inst['jobs'][0]])}"


# ----------------------------------------------------------------------------- splits
def _rows() -> list[dict]:
    return [r for r in schedbench.load() if r["source_family"] in FAMILIES]


def item_id(row: dict) -> str:
    return f"schedbench-{row['instance_id']}"  # the harness id (suite p2)


def diagnostic_ids(rows: list[dict]) -> set[str]:
    """The 80 items already used: the p2 'heldout' subset (seed 0, 40 per family)."""
    return {f"schedbench-{i}" for i in schedbench.eval_ids(rows)}


def _allocate(avail: dict[str, int], n: int) -> dict[str, int]:
    """Proportional allocation by largest remainder (ties: family name)."""
    total = sum(avail.values())
    if n >= total:
        return dict(avail)
    raw = {f: n * a / total for f, a in avail.items()}
    out = {f: int(x) for f, x in raw.items()}
    rest = n - sum(out.values())
    for f in sorted(raw, key=lambda f: (-(raw[f] - out[f]), f))[:rest]:
        out[f] += 1
    return out


def build_splits(rows: list[dict] | None = None, seed: int = SPLIT_SEED) -> dict:
    """Deterministic: same release + same seed -> same manifest. Reads only ids, names and (for the secondary
    cluster) the JSP text size; never bks and never any result."""
    rows = rows if rows is not None else _rows()
    diag = diagnostic_ids(rows)
    renders = collections.Counter(r["source_instance"] for r in rows)
    items: dict[str, dict] = {}
    for r in rows:
        items[item_id(r)] = {
            "instance_id": r["instance_id"], "source_family": r["source_family"],
            "source_instance": r["source_instance"],
            "family": instance_family(r["source_family"], r["source_instance"]),
            "generator_group": generator_group(r["source_family"], r["source_instance"], r["problem_text"]),
            "difficulty": r["difficulty"],
        }
    # a source instance with any rendering in the diagnostic set is diagnostic as a whole (group-level)
    diag_groups = {items[i]["source_instance"] for i in diag}
    split: dict[str, str] = {}
    alloc_report = {}
    for fam in FAMILIES:
        groups: dict[str, dict[str, list[str]]] = collections.defaultdict(lambda: collections.defaultdict(list))
        for i, it in items.items():
            if it["source_family"] == fam and it["source_instance"] not in diag_groups:
                groups[it["family"]][it["source_instance"]].append(i)
        avail = {f: sum(len(v) for v in g.values()) for f, g in groups.items()}
        quota = _allocate(avail, HELDOUT_N[fam])
        rng = random.Random(f"{seed}:{fam}")
        for f in sorted(groups):
            keys = sorted(groups[f])
            picked = set(rng.sample(keys, min(quota[f], len(keys))))  # one rendering per group in v1
            for k in keys:
                for i in groups[f][k]:
                    split[i] = "heldout" if k in picked else "dev"
        alloc_report[fam] = {f: {"available": avail[f], "heldout": quota[f]} for f in sorted(avail)}
    for i in items:
        if items[i]["source_instance"] in diag_groups:
            split[i] = "diagnostic"
    ids = {s: sorted((i for i in items if split[i] == s), key=lambda x: int(x.split("-")[1]))
           for s in ("diagnostic", "heldout", "dev")}
    counts = {s: {fam: collections.Counter(items[i]["family"] for i in ids[s] if items[i]["source_family"] == fam)
                  for fam in FAMILIES} for s in ids}
    body = {
        "benchmark": "SCHEDBench v1 (HF SCHEDBench/SCHEDBench)",
        "revision": SCHEDBENCH_SHA,
        "families": list(FAMILIES),
        "seed": seed,
        "rule": ("strata = source-instance family (JSPLib: abz, dmu, ft, la, orb, swv, ta, tai, yn; RCPSP-SM: j30, "
                 "j60, j90, j120); diagnostic = the 80 items already used (schedbench.eval_ids); held-out = per "
                 "family a seeded simple random sample of source-instance groups (random.Random(f'{seed}:{family}')"
                 ".sample over sorted source_instance names), proportional allocation by largest remainder of "
                 f"{HELDOUT_N} over the non-diagnostic items; dev = the rest"),
        "renderings_per_source_instance": dict(collections.Counter(renders.values())),
        "allocation": alloc_report,
        "counts": {s: {fam: dict(sorted(c.items())) for fam, c in v.items()} for s, v in counts.items()},
        "totals": {s: len(v) for s, v in ids.items()},
        "splits": ids,
        "items": {i: items[i] for i in sorted(items, key=lambda x: int(x.split("-")[1]))},
    }
    body["heldout_sha256"] = hashlib.sha256("\n".join(ids["heldout"]).encode()).hexdigest()
    return body


def _canonical(body: dict) -> bytes:
    return (json.dumps(body, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def write_manifest(body: dict | None = None) -> str:
    """Write the manifest and its sha256 seal. Refuses to overwrite an existing, different manifest."""
    body = body or build_splits()
    data = _canonical(body)
    digest = hashlib.sha256(data).hexdigest()
    if MANIFEST.exists() and MANIFEST.read_bytes() != data:
        raise RuntimeError("a different sealed manifest exists; a sealed split is never re-drawn")
    V2_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_bytes(data)
    SEAL.write_text(f"{digest}  splits_v2.json\n", encoding="ascii")
    return digest


def load_manifest(verify: bool = True) -> dict:
    data = MANIFEST.read_bytes()
    if verify:
        want = SEAL.read_text(encoding="ascii").split()[0]
        got = hashlib.sha256(data).hexdigest()
        if got != want:
            raise RuntimeError(f"manifest seal mismatch: {got} != {want}")
    body = json.loads(data)
    if verify and hashlib.sha256("\n".join(body["splits"]["heldout"]).encode()).hexdigest() != body["heldout_sha256"]:
        raise RuntimeError("held-out id list does not match heldout_sha256")
    return body


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["seal"]:
        print(write_manifest())
