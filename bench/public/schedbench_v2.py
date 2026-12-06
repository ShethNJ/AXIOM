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




def split_ids(split: str) -> list[str]:
    return list(load_manifest()["splits"][split])


def rows_for(split: str) -> list[dict]:
    by_id = {item_id(r): r for r in _rows()}
    return [by_id[i] for i in split_ids(split)]


# ----------------------------------------------------------------------------- information boundary
# A system may read problem_text + prompt_text and nothing else: never bks, never source_instance /
# source_family / difficulty / instance_id, never canonical source files the text does not contain.
VISIBLE_KEYS = ("problem_text", "prompt_text")
E2E_LABEL = "end-to-end engine (text -> parse -> SchedProblem -> dispatch.solve -> render)"
LEGACY_LABEL = "legacy heuristic (text -> parse -> GT-MWKR / serial SGS-LFT -> render), unchanged code path"
GOLD_LABEL = "structure-on-gold (diagnostic, not end-to-end)"


def visible(row: dict) -> dict:
    """The only view of an item a system receives."""
    return {k: row[k] for k in VISIBLE_KEYS}


def detect_family(prompt_text: str) -> str:
    """Family from the official response-format text alone (checked against source_family on every item of
    the release in tests/test_schedbench_v2.py)."""
    if re.search(r"<ItemName> step 1: start=<integer>", prompt_text):
        return "JSPLib"
    if re.search(r"<ActivityName>: start=<integer>, mode=<integer>", prompt_text):
        return "RCPSP-MM"
    if re.search(r"^<ActivityName>: <integer>$", prompt_text, re.M):
        return "RCPSP-SM"
    return "unknown"


def jsp_problem(inst: dict):
    """Parsed JSP text -> (SchedProblem, task id -> (job name, step))."""
    from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task
    machines = sorted({mc for seq in inst["ops"].values() for mc, _ in seq})
    mid = {m: f"m{i}" for i, m in enumerate(machines)}
    tasks, precs, back = [], [], {}
    for ji, j in enumerate(inst["jobs"]):
        for k, (mc, d) in enumerate(inst["ops"][j], 1):
            tid = f"j{ji}s{k}"
            tasks.append(Task(id=tid, modes=[Mode(duration=d, demands={mid[mc]: 1})], label=f"{j} step {k}"))
            back[tid] = (j, k)
            if k > 1:
                precs.append(Precedence(before=f"j{ji}s{k - 1}", after=tid))
    res = [Resource(id=mid[m], capacity=1, label=m) for m in machines]
    return SchedProblem(name="schedbench-text", kind="jobshop", tasks=tasks, precedences=precs, resources=res,
                        source={"from": "problem_text"}), back


def rcpsp_problem(inst):
    """Parsed RCPSP-SM text -> (SchedProblem, task id -> activity name). The start milestone gets deadline 0
    (the official rule 'start milestone at 0'); every activity precedes the finish milestone (parser's implicit
    arcs), so the finish milestone starts at the makespan."""
    from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task
    tid = {n: f"a{i}" for i, n in enumerate(inst.names)}
    rid = {r: f"r{i}" for i, r in enumerate(sorted(inst.cap))}
    tasks = [Task(id=tid[n], modes=[Mode(duration=inst.dur[n],
                                         demands={rid[r]: q for r, q in inst.demand[n].items() if q})],
                  deadline=(0 if n == inst.start else None), label=n) for n in inst.names]
    precs = [Precedence(before=tid[p], after=tid[s]) for s in inst.names for p in sorted(inst.preds[s])]
    res = [Resource(id=rid[r], capacity=c, label=r) for r, c in sorted(inst.cap.items())]
    return SchedProblem(name="schedbench-text", kind="rcpsp", tasks=tasks, precedences=precs, resources=res,
                        source={"from": "problem_text"}), {v: k for k, v in tid.items()}


def _sol_fields(sol) -> dict:
    return {"status": sol.status, "proved_optimal": sol.status == "optimal", "objective": sol.objective,
            "bound": sol.bound, "gap_proven": sol.gap_proven, "solver": sol.solver,
            "engine_version": sol.engine_version, "time_s": sol.time_s, "budget_s": sol.budget_s,
            "workers": sol.workers, "seed": sol.seed, "warm_start": sol.warm_start, "checked": sol.checked,
            "check_detail": sol.check_detail, "unsupported": list(sol.unsupported), "notes": list(sol.notes)}


def solve_e2e(view, budget_s: float = 5.0, workers: int = 8, seed: int = 0, engine: str = "auto") -> dict:
    """End-to-end engine row. Reads view['problem_text'] and view['prompt_text'] ONLY (the test hands it a
    mapping that raises on any other access). Returns {"schedule": str | None, ...solver fields}."""
    from cpath.engine.opt import dispatch
    from . import rcpsp
    text, prompt = view["problem_text"], view["prompt_text"]
    fam = detect_family(prompt)
    out = {"family_detected": fam, "schedule": None}
    try:
        if fam == "JSPLib":
            inst = schedbench.parse_jsp(text)
            prob, back = jsp_problem(inst)
        elif fam == "RCPSP-SM":
            inst = rcpsp.parse(text)
            prob, back = rcpsp_problem(inst)
        else:
            return out | {"status": "unsupported_family", "proved_optimal": False}
    except schedbench.ParseError as exc:
        return out | {"status": "parse_failure", "proved_optimal": False, "reason": str(exc)}
    sol = dispatch.solve(prob, budget_s=budget_s, engine=engine, workers=workers, seed=seed)
    out |= _sol_fields(sol)
    if sol.status in ("optimal", "feasible") and sol.checked:
        if fam == "JSPLib":
            out["schedule"] = schedbench.render({back[t]: s for t, s in sol.starts.items()}, inst)
        else:
            out["schedule"] = rcpsp.render(inst, {back[t]: s for t, s in sol.starts.items()})
    return out


def solve_legacy(view) -> dict:
    """Legacy row: schedbench.solve_text, the unchanged code path of harness suite p2 run_engine. The family
    comes from the response-format text (identical to source_family on every item; see tests)."""
    fam = detect_family(view["prompt_text"])
    try:
        return {"family_detected": fam, "status": "heuristic", "proved_optimal": False,
                "schedule": schedbench.solve_text(fam, view["problem_text"])}
    except schedbench.ParseError as exc:
        return {"family_detected": fam, "status": "parse_failure", "proved_optimal": False, "schedule": None,
                "reason": str(exc)}


# ----------------------------------------------------------------------------- structure-on-gold diagnostic
def parse_psplib_sm(text: str, name: str = ""):
    """Canonical PSPLIB single-mode .sm file -> SchedProblem (job 1 = source, deadline 0)."""
    from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task
    lines = text.splitlines()

    def block(head: str) -> list[list[int]]:
        i = next(k for k, ln in enumerate(lines) if ln.strip().startswith(head))
        rows = []
        for ln in lines[i + 1:]:
            s = ln.strip()
            if s.startswith("*"):
                break
            if s and re.fullmatch(r"[\d\s]+", s):
                rows.append([int(x) for x in s.split()])
        return rows

    prec = block("PRECEDENCE RELATIONS:")
    req = block("REQUESTS/DURATIONS:")
    avail = block("RESOURCEAVAILABILITIES:")[0]
    if any(r[1] != 1 for r in prec):
        raise ValueError("multi-mode file: not a single-mode .sm")
    succ = {r[0]: r[3:3 + r[2]] for r in prec}
    dur = {r[0]: r[2] for r in req}
    dem = {r[0]: r[3:] for r in req}
    if set(succ) != set(dur) or any(len(v) != len(avail) for v in dem.values()):
        raise ValueError("inconsistent .sm blocks")
    jobs = sorted(dur)
    tasks = [Task(id=str(j), modes=[Mode(duration=dur[j], demands={f"R{k + 1}": q for k, q in enumerate(dem[j]) if q})],
                  deadline=(0 if j == jobs[0] else None), label=f"job {j}") for j in jobs]
    precs = [Precedence(before=str(j), after=str(s)) for j in jobs for s in succ[j]]
    res = [Resource(id=f"R{k + 1}", capacity=c) for k, c in enumerate(avail)]
    return SchedProblem(name=name, kind="rcpsp", tasks=tasks, precedences=precs, resources=res,
                        source={"from": "canonical PSPLIB .sm (gold structure)"})


def structure_on_gold(row: dict, budget_s: float = 5.0, workers: int = 8, seed: int = 0) -> dict:
    """DIAGNOSTIC, NOT END-TO-END: solves the canonical source structure (reads source_instance and a canonical
    file the text does not contain). Reported only as a separately named row; never merged with end-to-end."""
    base = {"row": GOLD_LABEL}
    if row["source_family"] != "RCPSP-SM":
        return base | {"status": "not_applicable",
                       "reason": "no loss of structure found in the JSPLib rendering (protocol section 1.3)"}
    path = DATA / "psplib" / row["source_instance"]
    if not path.exists():
        return base | {"status": "not_available",
                       "reason": f"canonical PSPLIB file absent ({path.relative_to(DATA).as_posix()}); not downloaded"}
    from cpath.engine.opt import dispatch
    prob = parse_psplib_sm(path.read_text(encoding="utf-8", errors="replace"), row["source_instance"])
    sol = dispatch.solve(prob, budget_s=budget_s, workers=workers, seed=seed)
    out = base | _sol_fields(sol)
    if sol.status in ("optimal", "feasible") and sol.checked:
        out["makespan"] = sol.objective
        out["gap"] = schedbench.gap(sol.objective, row["bks"])
    return out


# ----------------------------------------------------------------------------- scoring (existing checkers, unchanged)
def score(row: dict, schedule) -> dict:
    """schedbench.score_text unchanged (our checkers + gap()); a missing schedule is a failure."""
    if not isinstance(schedule, str):
        return {"feasible": False, "makespan": None, "gap": None, "joint": False, "verified": False,
                "reason": "no schedule"}
    res = schedbench.score_text(row["source_family"], row["problem_text"], schedule, row["bks"])
    res["below_bks"] = bool(res["feasible"] and res["makespan"] is not None and res["makespan"] < row["bks"])
    return res


# ----------------------------------------------------------------------------- Amendment 1: benchmark artifacts
# The RCPSP-SM rendering can drop precedence arcs (protocol 1.3). An exact solver on the text can then beat a proven
# optimum without optimising better. These helpers flag such items from the TEXT ALONE (before any run) and from the
# scored makespan; they are used for every row (engine, legacy, model rows) alike. Never an input to a system.
LOSSY_SHAPE = re.compile(r"^\s*(.+?) must finish before (.+?) can start\.?\s*$", re.M)
LOSSY_FLAGS = V2_DIR / "rcpsp_sm_lossy_flags_v2.json"
LOSSY_SEAL = V2_DIR / "rcpsp_sm_lossy_flags_v2.sha256"


def lossy_text_lines(problem_text: str) -> int:
    """Number of sentences of the shape '{predecessor} must finish before {successor_lower} can start.' (structs
    single[0] == multi[0]); > 0 means the text may omit arcs. Read from the text only."""
    return len(LOSSY_SHAPE.findall(problem_text))


def bks_proven_optimal(source_family: str, source_instance: str) -> bool:
    """True only where the BKS is known to be a proven optimum offline: RCPSP-SM j30 (Datagen bks.py reads
    j30opt.sm). JSPLib and j60-j120 BKS are 'best known' here (optimality not verifiable offline)."""
    return source_family == "RCPSP-SM" and instance_family(source_family, source_instance) == "j30"


def build_lossy_flags(rows: list[dict] | None = None) -> dict:
    rows = rows if rows is not None else _rows()
    man = load_manifest()
    where = {i: s for s, ids in man["splits"].items() for i in ids}
    items = {item_id(r): lossy_text_lines(r["problem_text"]) for r in rows if r["source_family"] == "RCPSP-SM"}
    counts: dict = {}
    for i, n in items.items():
        fam = man["items"][i]["family"]
        c = counts.setdefault(where[i], {}).setdefault(fam, {"lossy": 0, "clean": 0})
        c["lossy" if n else "clean"] += 1
    order = sorted(items, key=lambda x: int(x.split("-")[1]))
    return {"rule": "RCPSP-SM item is 'lossy-shape' iff its problem_text has >= 1 sentence matching pattern; "
                    "computed from the text only, before any v2 run (protocol Amendment 1)",
            "pattern": LOSSY_SHAPE.pattern, "revision": SCHEDBENCH_SHA,
            "splits_manifest_sha256": SEAL.read_text(encoding="ascii").split()[0],
            "counts": {s: dict(sorted(v.items())) for s, v in sorted(counts.items())},
            "clean_ids": {s: [i for i in order if where[i] == s and items[i] == 0] for s in ("diagnostic", "heldout", "dev")},
            "items": {i: items[i] for i in order}}


def write_lossy_flags(body: dict | None = None) -> str:
    body = body or build_lossy_flags()
    data = _canonical(body)
    if LOSSY_FLAGS.exists() and LOSSY_FLAGS.read_bytes() != data:
        raise RuntimeError("a different sealed lossy-flag file exists")
    LOSSY_FLAGS.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    LOSSY_SEAL.write_text(f"{digest}  {LOSSY_FLAGS.name}\n", encoding="ascii")
    return digest


def load_lossy_flags(verify: bool = True) -> dict:
    data = LOSSY_FLAGS.read_bytes()
    if verify and hashlib.sha256(data).hexdigest() != LOSSY_SEAL.read_text(encoding="ascii").split()[0]:
        raise RuntimeError("lossy-flag seal mismatch")
    return json.loads(data)


# Amendment 1, point 6: held-out items exposed to a v2 engine during development (disclosed by wOPT-A via H1).
# The split and its seal are unchanged; exclusion from the PRIMARY analysis is a pre-declared analysis rule.
EXPOSURE = V2_DIR / "heldout_exposure_v2.json"
EXPOSURE_SEAL = V2_DIR / "heldout_exposure_v2.sha256"


def load_exposure(verify: bool = True) -> dict:
    if not EXPOSURE.exists():
        return {"exposed": {}}
    data = EXPOSURE.read_bytes()
    if verify and hashlib.sha256(data).hexdigest() != EXPOSURE_SEAL.read_text(encoding="ascii").split()[0]:
        raise RuntimeError("exposure-declaration seal mismatch")
    return json.loads(data)


def write_exposure(body: dict) -> str:
    data = _canonical(body)
    if EXPOSURE.exists() and EXPOSURE.read_bytes() != data:
        raise RuntimeError("a different sealed exposure declaration exists; append an amendment instead")
    EXPOSURE.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    EXPOSURE_SEAL.write_text(f"{digest}  {EXPOSURE.name}\n", encoding="ascii")
    return digest


def annotate(rec: dict, manifest: dict | None = None, flags: dict | None = None) -> dict:
    """Artifact fields for ANY scored record with item_id, feasible, makespan, below_bks (engine, legacy, model
    rows): lossy_text_lines, bks_proven_optimal, below_proven_optimal. Uses only the sealed files + the record."""
    manifest = manifest or load_manifest()
    flags = flags or load_lossy_flags()
    it = manifest["items"][rec["item_id"]]
    proven = bks_proven_optimal(it["source_family"], it["source_instance"])
    exposed = load_exposure()["exposed"]
    return rec | {"lossy_text_lines": flags["items"].get(rec["item_id"], 0) if it["source_family"] == "RCPSP-SM" else 0,
                  "bks_proven_optimal": proven,
                  "exposed_to_engine_dev": rec["item_id"] in exposed,
                  "below_proven_optimal": bool(rec.get("below_bks") and proven)}


# ----------------------------------------------------------------------------- runner
def _git(*args: str) -> str:
    import subprocess
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=Path(__file__).parent,
                              timeout=30).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def provenance() -> dict:
    try:
        import ortools
        ov = ortools.__version__
    except ImportError:
        ov = None
    from cpath.engine.opt import dispatch
    return {"commit": _git("rev-parse", "HEAD"), "dirty": bool(_git("status", "--porcelain")),
            "ortools": ov, "engine_version": dispatch.ENGINE_VERSION, "solvers_registered": dispatch.solvers(),
            "release": SCHEDBENCH_SHA, "manifest_sha256": SEAL.read_text(encoding="ascii").split()[0]}


def run_item(row: dict, system: str, budget_s: float | None = None, workers: int = 8, seed: int = 0) -> dict:
    """One record. The system call receives visible(row) (end-to-end, legacy) or the full row (gold diagnostic,
    labelled). Scoring reads bks afterwards."""
    import time
    t0 = time.perf_counter()
    if system == "e2e":
        out = solve_e2e(visible(row), budget_s=budget_s, workers=workers, seed=seed)
        label = E2E_LABEL
    elif system == "legacy":
        out = solve_legacy(visible(row))
        label = LEGACY_LABEL
    elif system == "gold":
        out = structure_on_gold(row, budget_s=budget_s, workers=workers, seed=seed)
        label = GOLD_LABEL
    else:
        raise ValueError(system)
    wall = round(time.perf_counter() - t0, 3)
    rec = {"item_id": item_id(row), "system": system, "row_label": label, "budget_s": budget_s,
           "workers": workers, "seed": seed, "wall_s": wall,
           "family": instance_family(row["source_family"], row["source_instance"]),
           "source_family": row["source_family"]}
    if system == "gold":
        return rec | out
    if system == "legacy":
        rec["budget_s"] = rec["workers"] = rec["seed"] = None  # deterministic one-pass heuristic: no budget
    # the requested budget/workers/seed stay when the dispatcher did not stamp them (no solver ran)
    rec |= {k: v for k, v in out.items() if k != "schedule" and not (k in rec and v is None)}
    rec["pending"] = out.get("status") == "unsupported"  # no solver registered yet (wOPT-A/B not landed)
    sc = score(row, out.get("schedule"))
    rec |= {"parsed": out.get("status") not in ("parse_failure", "unsupported_family"),
            "feasible": sc["feasible"], "makespan": sc["makespan"], "gap": sc["gap"], "joint": sc["joint"],
            "verified": sc["verified"], "possibly_underspecified_lines": sc.get("possibly_underspecified_lines"),
            "below_bks": sc.get("below_bks", False), "check_reason": sc["reason"]}
    return annotate(rec)


PROTOCOL = Path(__file__).with_name("SCHEDBENCH_V2_PROTOCOL.md")
RESULTS_V2 = Path(__file__).resolve().parents[2] / "results" / "schedbench_v2"


def run(split: str, systems=("legacy", "e2e"), budgets=(1.0, 5.0, 30.0, 60.0), workers: int = 8, seeds=(0,),
        out_dir: Path | None = None, authorised_by: str | None = None, limit: int | None = None) -> list[Path]:
    """Append-only JSONL per (system, budget, workers, seed). Existing records are kept (resume), never rewritten.
    The held-out split needs an explicit authorisation string (H1 only), a verified seal and a committed protocol."""
    if split not in ("diagnostic", "dev", "heldout"):
        raise ValueError(split)
    if split == "heldout":
        if not authorised_by:
            raise PermissionError("held-out run needs authorised_by (only H1 authorises the held-out run)")
        if not _git("ls-files", "--error-unmatch", str(PROTOCOL)) or _git("status", "--porcelain", str(PROTOCOL)):
            raise PermissionError("protocol must be committed (and unmodified) before any held-out run")
    load_manifest(verify=True)
    rows = rows_for(split)[: limit or None]
    prov = provenance() | {"split": split, "authorised_by": authorised_by}
    out_dir = Path(out_dir or RESULTS_V2 / split)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for system in systems:
        for b in (budgets if system != "legacy" else (None,)):
            for sd in (seeds if system != "legacy" else (0,)):
                p = out_dir / f"{system}_b{b}_w{workers}_s{sd}.jsonl"
                done = set()
                if p.exists():
                    done = {json.loads(ln)["item_id"] for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()}
                with open(p, "a", encoding="utf-8") as fh:
                    for r in rows:
                        if item_id(r) in done:
                            continue
                        rec = run_item(r, system, b, workers, sd) | {"provenance": prov}
                        fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                        fh.flush()
                paths.append(p)
    return paths


# ----------------------------------------------------------------------------- statistics
def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p (binomial on the discordant pairs, p = 1/2)."""
    import math
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def cluster_bootstrap_mean(values: dict[str, list[float]], b: int = 2000, seed: int = 0) -> list[float] | None:
    """Percentile 95 % CI of the item mean, resampling clusters with replacement."""
    keys = [k for k, v in values.items() if v]
    if not keys:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(b):
        xs = [x for k in (rng.choice(keys) for _ in keys) for x in values[k]]
        means.append(sum(xs) / len(xs))
    means.sort()
    return [means[int(0.025 * b)], means[int(0.975 * b) - 1]]


def _block(rs: list[dict], leg: dict, groups: dict) -> dict:
    from .common import wilson
    n = len(rs)
    blk: dict = {"n": n}
    if n == 0:
        return blk
    for key in ("parsed", "feasible", "verified", "joint", "proved_optimal", "below_bks", "below_proven_optimal"):
        k = sum(bool(r.get(key)) for r in rs)
        blk[key] = {"k": k, "rate": k / n, "wilson95": list(wilson(k, n))}
    gaps = sorted(r["gap"] for r in rs if r["gap"] is not None)
    blk["gap_mean_on_feasible"] = sum(gaps) / len(gaps) if gaps else None
    blk["gap_median_on_feasible"] = gaps[len(gaps) // 2] if gaps else None
    if leg:
        pairs = [(r, leg[r["item_id"]]) for r in rs if r["item_id"] in leg]
        paired: dict = {"n_pairs": len(pairs)}
        for key in ("joint", "feasible"):
            b_ = sum(1 for a, l in pairs if a[key] and not l[key])
            c_ = sum(1 for a, l in pairs if l[key] and not a[key])
            paired[key] = {"system_only": b_, "legacy_only": c_, "mcnemar_exact_p": mcnemar_exact(b_, c_)}
        diffs = [(a, a["gap"] - l["gap"]) for a, l in pairs if a["gap"] is not None and l["gap"] is not None]
        by_fam: dict[str, list[float]] = collections.defaultdict(list)
        by_grp: dict[str, list[float]] = collections.defaultdict(list)
        for a, d in diffs:
            by_fam[a["family"]].append(d)
            by_grp[groups.get(a["item_id"], a["item_id"])].append(d)
        paired["gap_diff"] = {
            "n_both_feasible": len(diffs),
            "mean": (sum(d for _, d in diffs) / len(diffs)) if diffs else None,
            "cluster_bootstrap95_by_family": cluster_bootstrap_mean(by_fam),
            "cluster_bootstrap95_by_generator_group": cluster_bootstrap_mean(by_grp),
            "n_clusters_family": len(by_fam), "n_clusters_group": len(by_grp)}
        blk["paired_vs_legacy"] = paired
    return blk


def summarise(records: list[dict], legacy: list[dict] | None = None, manifest: dict | None = None,
              flags: dict | None = None) -> dict:
    """Per benchmark family: Wilson intervals; paired vs legacy: exact McNemar on joint and feasible, paired gap
    difference with cluster bootstrap by family (primary) and by generator group (sensitivity).
    Amendment 1: every record (system and legacy alike) is annotated from the sealed files; artifacts (makespan
    below BKS / below a proven-optimal BKS) are counted and listed per family; RCPSP-SM is reported (a) as scored
    and (b) on the clean-text subset (no lossy-shape sentence)."""
    manifest = manifest or load_manifest()
    flags = flags if flags is not None else load_lossy_flags()
    groups = {i: it["generator_group"] for i, it in manifest["items"].items()}
    records = [annotate(r, manifest, flags) for r in records]
    leg = {r["item_id"]: annotate(r, manifest, flags) for r in (legacy or [])}
    out = {}
    for fam in FAMILIES:
        rs = [r for r in records if r["source_family"] == fam]
        if not rs:
            continue
        if any(r.get("pending") for r in rs):
            out[fam] = {"n": len(rs), "status": "pending",
                        "pending_items": sum(bool(r.get("pending")) for r in rs),
                        "note": "dispatch returned 'unsupported' (no solver registered); no score is reported"}
            continue
        blk = {"status": "scored", **_block(rs, leg, groups)}
        exposed = [r["item_id"] for r in rs if r.get("exposed_to_engine_dev")]
        if exposed:
            blk["analysis"] = (f"SECONDARY: all {len(rs)} items, including {len(exposed)} exposed to a v2 engine during "
                               "development (Amendment 1 point 6)")
            blk["exposed_items"] = sorted(exposed, key=lambda x: int(x.split("-")[1]))
            unexp = [r for r in rs if not r.get("exposed_to_engine_dev")]
            blk["primary_unexposed"] = {"analysis": f"PRIMARY: {len(unexp)} unexposed items",
                                        **_block(unexp, {i: l for i, l in leg.items()
                                                         if not l.get("exposed_to_engine_dev")}, groups)}
        blk["artifacts"] = {
            "below_bks": sorted((r["item_id"] for r in rs if r.get("below_bks")), key=lambda x: int(x.split("-")[1])),
            "below_proven_optimal": sorted((r["item_id"] for r in rs if r.get("below_proven_optimal")),
                                           key=lambda x: int(x.split("-")[1])),
            "legacy_below_bks": sorted((i for i, l in leg.items() if l["source_family"] == fam and l.get("below_bks")),
                                       key=lambda x: int(x.split("-")[1])),
        }
        if fam == "RCPSP-SM":
            clean = [r for r in rs if r["lossy_text_lines"] == 0]
            blk["scoring"] = "(a) as scored by our unchanged checker (feasible = feasible for the text)"
            blk["clean_text_subset"] = {"scoring": "(b) sensitivity: items whose text has no lossy-shape sentence",
                                        "n_excluded_lossy": len(rs) - len(clean),
                                        **_block(clean, {i: l for i, l in leg.items() if l["lossy_text_lines"] == 0},
                                                 groups)}
        out[fam] = blk
    return out


# ----------------------------------------------------------------------------- audit (dev + diagnostic ONLY)
def _cpsat_text_optimum(family: str, text: str, time_limit: float = 30.0, workers: int = 8) -> dict:
    """Independent minimal CP-SAT model of the PARSED TEXT (not the engine), for the rendering audit."""
    from ortools.sat.python import cp_model
    from . import rcpsp
    m = cp_model.CpModel()
    if family == "JSPLib":
        inst = schedbench.parse_jsp(text)
        hor = sum(d for seq in inst["ops"].values() for _, d in seq)
        mach = collections.defaultdict(list)
        ends = []
        for j, seq in inst["ops"].items():
            prev = None
            for mc, d in seq:
                s = m.new_int_var(0, hor, "")
                e = m.new_int_var(0, hor, "")
                mach[mc].append(m.new_interval_var(s, d, e, ""))
                if prev is not None:
                    m.add(s >= prev)
                prev = e
            ends.append(prev)
        for iv in mach.values():
            m.add_no_overlap(iv)
    else:
        inst = rcpsp.parse(text)
        hor = sum(inst.dur.values())
        st = {n: m.new_int_var(0, hor, "") for n in inst.names}
        ivs = {n: m.new_fixed_size_interval_var(st[n], inst.dur[n], "") for n in inst.names}
        for s, ps in inst.preds.items():
            for p in ps:
                m.add(st[s] >= st[p] + inst.dur[p])
        for r, c in inst.cap.items():
            use = [(ivs[n], inst.demand[n].get(r, 0)) for n in inst.names if inst.demand[n].get(r, 0)]
            if use:
                m.add_cumulative([u[0] for u in use], [u[1] for u in use], c)
        ends = [st[n] + inst.dur[n] for n in inst.names]
    mk = m.new_int_var(0, hor, "mk")
    m.add_max_equality(mk, ends)
    m.minimize(mk)
    sv = cp_model.CpSolver()
    sv.parameters.max_time_in_seconds = time_limit
    sv.parameters.num_workers = workers
    sv.parameters.random_seed = 0
    stt = sv.solve(m)
    return {"status": sv.status_name(stt), "objective": (int(sv.objective_value) if stt in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None),
            "bound": int(sv.best_objective_bound), "lossy_lines": getattr(inst, "lossy_lines", 0)}


def audit_text_relaxation(splits=("diagnostic", "dev"), sm_sizes=("j30",), jsp_max_ops: int = 225,
                          time_limit: float = 30.0) -> list[dict]:
    """Rendering audit: proven text optimum vs BKS. j30 BKS are proven optima (Datagen bks.py reads j30opt.sm),
    so a proven text optimum < BKS means the text admits schedules the source forbids. Refuses held-out items."""
    held = set(split_ids("heldout"))
    out = []
    for sp in splits:
        if sp == "heldout":
            raise PermissionError("the audit never touches held-out items")
        for r in rows_for(sp):
            assert item_id(r) not in held
            fam = instance_family(r["source_family"], r["source_instance"])
            if r["source_family"] == "RCPSP-SM" and fam not in sm_sizes:
                continue
            if r["source_family"] == "JSPLib":
                inst = schedbench.parse_jsp(r["problem_text"])
                if sum(len(s) for s in inst["ops"].values()) > jsp_max_ops:
                    continue
            res = _cpsat_text_optimum(r["source_family"], r["problem_text"], time_limit)
            out.append({"item_id": item_id(r), "split": sp, "source_instance": r["source_instance"],
                        "bks": r["bks"], **res})
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify-seal")
    sub.add_parser("seal-lossy-flags")
    a = sub.add_parser("audit")
    a.add_argument("--time-limit", type=float, default=30.0)
    r_ = sub.add_parser("run")
    r_.add_argument("--split", required=True, choices=["diagnostic", "dev", "heldout"])
    r_.add_argument("--systems", default="legacy,e2e")
    r_.add_argument("--budgets", default="1,5,30,60")
    r_.add_argument("--workers", type=int, default=8)
    r_.add_argument("--seeds", default="0")
    r_.add_argument("--authorised-by", default=None)
    r_.add_argument("--limit", type=int, default=None)
    s_ = sub.add_parser("summarise")
    s_.add_argument("system_jsonl")
    s_.add_argument("--legacy-jsonl", default=None)
    args = ap.parse_args()
    if args.cmd == "verify-seal":
        m_ = load_manifest(verify=True)
        print("seal OK", SEAL.read_text(encoding="ascii").split()[0], m_["totals"])
        if LOSSY_FLAGS.exists():
            load_lossy_flags(verify=True)
            print("lossy-flag seal OK", LOSSY_SEAL.read_text(encoding="ascii").split()[0])
    elif args.cmd == "seal-lossy-flags":
        print(write_lossy_flags())
    elif args.cmd == "audit":
        res = audit_text_relaxation(time_limit=args.time_limit)
        print(json.dumps(res, indent=1))
    elif args.cmd == "run":
        for p in run(args.split, tuple(args.systems.split(",")), tuple(float(x) for x in args.budgets.split(",")),
                     args.workers, tuple(int(x) for x in args.seeds.split(",")), authorised_by=args.authorised_by,
                     limit=args.limit):
            print(p)
    elif args.cmd == "summarise":
        def _read(p):
            return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]
        print(json.dumps(summarise(_read(args.system_jsonl), _read(args.legacy_jsonl) if args.legacy_jsonl else None),
                         indent=1))
