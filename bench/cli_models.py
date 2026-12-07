"""Run benchmark items through vendor CLIs (Codex CLI, Antigravity CLI) and score them with the suites' own scorers.

Why a separate runner: this machine has no API keys, but it has logged-in vendor CLIs. Those CLIs are agent
harnesses (they carry their own system prompt and could use tools), so every record says exactly how the answer
was produced. Claude rows come from Claude Code subagents and are imported with `import-claude`.

    python -m bench.cli_models plan                         # write + print the fixed item sample (run first)
    python -m bench.cli_models run --vendor codex --jobs 6  # GPT-6.2-Astra, xhigh, read-only sandbox, empty dir
    python -m bench.cli_models run --vendor agy --jobs 6    # Gemini 4 Neon, xhigh, --sandbox, empty dir
    python -m bench.cli_models export-claude --batch 25     # prompt batches for Claude Code subagents
    python -m bench.cli_models import-claude FILE.json      # answers returned by a subagent
    python -m bench.cli_models score                        # table from every record on disk

Rules (fixed in results/cli_runs/PLAN.md before any answer existed):
- the item sample is chosen by sha256(item_id) order, first N per suite; never re-drawn;
- every item is attempted once; timeouts, errors and unparseable replies are FAILURES and stay in the table;
- prompts: the suite's official prompt (direct_prompt) or the harness template (baseline.build_prompt) for CIB,
  preceded by one guard line forbidding tools; the same text for every vendor;
- the CLI runs in an empty temporary directory outside the repository; any tool use is recorded per item.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "cli_runs"
GUARD = ("Answer the question below directly from the text given. Do not use any tools, do not read or search "
         "any files, and do not search the web.\n\n")
SAMPLE = {"p3": 30, "p1": 30, "cib-c1": 20, "cib-c3": 20}  # fixed before any model answer existed
SPLIT = "heldout"
VENDORS = {
    "codex": {"model": "gpt-6.2-astra", "effort": "xhigh", "label": "GPT-6.2-Astra (xhigh) via Codex CLI"},
    "agy": {"model": "gemini-4-neon-xhigh", "effort": "xhigh", "label": "Gemini 4 Neon (XHigh) via Antigravity CLI"},
    "claude": {"model": "claude-opus-5-5", "effort": "high", "label": "Claude Opus 5.5 via Claude Code subagents"},
}
AGY = Path.home() / ".gemini" / "bin" / "agy.exe"
TIMEOUT_S = 900


def _suites():
    sys.path.insert(0, str(ROOT))
    from cpath import registry

    registry.load_plugins()
    return registry.SUITES


def sample(suites=None) -> dict[str, list[dict]]:
    suites = suites or _suites()
    out = {}
    for name, n in SAMPLE.items():
        items = suites[name].items(SPLIT)
        items = sorted(items, key=lambda it: hashlib.sha256(it["item_id"].encode()).hexdigest())[:n]
        out[name] = items
    return out


def prompt_for(suite, item) -> str:
    try:
        body = suite.direct_prompt(item)
    except (AttributeError, NotImplementedError):
        from bench import baseline

        docs, question = suite.visible_inputs(item)
        body = baseline.build_prompt(docs, question)
    return GUARD + body


def parse_for(suite, text: str):
    from bench import baseline

    if hasattr(suite, "parse_direct"):
        try:
            return suite.parse_direct(text)
        except Exception:  # noqa: BLE001 - an unparseable reply is a failure, recorded below
            return None
    return baseline.parse_answer(text)


def _rec_path(vendor: str, suite: str, item_id: str) -> Path:
    return OUT / vendor / suite / f"{item_id}.json"


# ----------------------------------------------------------------------------- vendor calls
def call_codex(prompt: str) -> dict:
    v = VENDORS["codex"]
    with tempfile.TemporaryDirectory(prefix="cp-codex-") as d:
        cmd = ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json", "-C", d,
               "-m", v["model"], "-c", f'model_reasoning_effort="{v["effort"]}"', "-"]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S,
                           cwd=d, shell=(os.name == "nt"))
        lat = time.perf_counter() - t0
    text, tools, usage, errors = "", [], {}, []
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        it = ev.get("item") or {}
        if ev.get("type") == "item.completed" and it.get("type") == "agent_message":
            text = it.get("text") or text
        elif ev.get("type") == "item.completed" and it.get("type") not in ("agent_message", "reasoning", "error"):
            tools.append(it.get("type"))
        elif ev.get("type") == "turn.completed":
            usage = ev.get("usage") or {}
        elif ev.get("type") in ("error", "turn.failed"):
            errors.append(str(ev)[:300])
    return {"raw_output": text, "tool_events": tools, "usage": usage, "latency_s": round(lat, 1),
            "exit_code": p.returncode, "errors": errors + ([p.stderr[-300:]] if p.returncode else [])}


def call_agy(prompt: str) -> dict:
    v = VENDORS["agy"]
    with tempfile.TemporaryDirectory(prefix="cp-agy-") as d:
        cmd = [str(AGY), "-p", prompt, "--model", v["model"], "--output-format", "json", "--sandbox"]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S, cwd=d)
        lat = time.perf_counter() - t0
    try:
        j = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        j = {}
    turns = j.get("num_turns")
    return {"raw_output": j.get("response") or "", "tool_events": (["num_turns>1"] if (turns or 1) > 1 else []),
            "usage": j.get("usage") or {}, "latency_s": round(lat, 1), "exit_code": p.returncode,
            "status_cli": j.get("status"), "errors": ([p.stderr[-300:]] if p.returncode or not j else [])}


CALLS = {"codex": call_codex, "agy": call_agy}


def run_one(vendor: str, suite_name: str, suite, item: dict) -> dict:
    path = _rec_path(vendor, suite_name, item["item_id"])
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    prompt = prompt_for(suite, item)
    rec = {"vendor": vendor, **VENDORS[vendor], "suite": suite_name, "split": SPLIT, "item_id": item["item_id"],
           "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()[:16], "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        rec.update(CALLS[vendor](prompt))
        rec["status"] = "ok" if rec["raw_output"] else "error"
    except subprocess.TimeoutExpired:
        rec.update({"status": "timeout", "raw_output": "", "tool_events": [], "errors": [f"timeout {TIMEOUT_S}s"]})
    except Exception as e:  # noqa: BLE001 - kept as a failure
        rec.update({"status": "error", "raw_output": "", "tool_events": [], "errors": [f"{type(e).__name__}: {e}"]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    return rec


def cmd_run(vendor: str, jobs: int) -> None:
    suites = _suites()
    todo = [(name, it) for name, items in sample(suites).items() for it in items]
    print(f"{vendor}: {len(todo)} items, {jobs} at a time ({VENDORS[vendor]['label']})", flush=True)
    done = 0
    with cf.ThreadPoolExecutor(jobs) as ex:
        futs = {ex.submit(run_one, vendor, n, suites[n], it): (n, it["item_id"]) for n, it in todo}
        for f in cf.as_completed(futs):
            n, iid = futs[f]
            r = f.result()
            done += 1
            print(f"[{done}/{len(todo)}] {vendor} {n} {iid} {r['status']} {r.get('latency_s')}s"
                  + (f" TOOLS={r['tool_events']}" if r.get("tool_events") else ""), flush=True)


# ----------------------------------------------------------------------------- SCHEDBench at medium effort
# User request 2026-12-06 23:05 IST: "SCHEDBench, run with opus medium, neon medium and gpt 6.2 sol medium".
SCHED_RUNS = {
    "codex-gpt-6.2-sol-medium": ("codex", "gpt-6.2-sol", "medium", "GPT-6.2-Sol (medium) via Codex CLI"),
    "agy-gemini-4-neon-medium": ("agy", "gemini-4-neon-medium", "medium", "Gemini 4 Neon (Medium) via Antigravity CLI"),
    "agy-claude-opus-5-5-medium": ("agy", "claude-opus-5-5-medium", "medium",
                                   "Claude Opus 5.5 (Medium) via Antigravity CLI"),
    # User request 2026-12-08 ~01:25 IST: "run the opus 5.5 medium runs on claude code" (amendment 7)
    "cc-claude-opus-5-5-medium": ("claude-code", "claude-opus-5-5", "medium",
                                  "Claude Opus 5.5 (medium) via Claude Code subagents, one fresh subagent per item"),
}
SCHED_SUITE = "p2"


def _codex_any(prompt: str, model: str, effort: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="cp-codex-") as d:
        cmd = ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json", "-C", d,
               "-m", model, "-c", f'model_reasoning_effort="{effort}"', "-"]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S,
                           cwd=d, shell=(os.name == "nt"))
        lat = time.perf_counter() - t0
    text, tools, usage, errors = "", [], {}, []
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        it = ev.get("item") or {}
        if ev.get("type") == "item.completed" and it.get("type") == "agent_message":
            text = it.get("text") or text
        elif ev.get("type") == "item.completed" and it.get("type") not in ("agent_message", "reasoning", "error"):
            tools.append(it.get("type"))
        elif ev.get("type") == "turn.completed":
            usage = ev.get("usage") or {}
        elif ev.get("type") in ("error", "turn.failed"):
            errors.append(str(ev)[:300])
    return {"raw_output": text, "tool_events": tools, "usage": usage, "latency_s": round(lat, 1),
            "exit_code": p.returncode, "errors": errors + ([p.stderr[-300:]] if p.returncode else [])}


def _agy_stdin(prompt: str, model: str) -> dict:
    """Prompt on stdin (stream-json): SCHEDBench prompts reach 60k chars, above the Windows argument limit."""
    msg = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}, ensure_ascii=False) + "\n"
    with tempfile.TemporaryDirectory(prefix="cp-agy-") as d:
        cmd = [str(AGY), "--input-format", "stream-json", "--output-format", "stream-json", "--model", model,
               "--sandbox", "-p="]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, input=msg, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S, cwd=d)
        lat = time.perf_counter() - t0
    res, tools = {}, []
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("event") == "result":
            res = ev.get("result") or {}
        elif ev.get("event") == "step_update":
            st = (ev.get("step_update") or {}).get("step_type")
            if st and st not in ("agent_response", "thinking", "user_input", "error_message") and st not in tools:
                tools.append(st)
    return {"raw_output": res.get("response") or "", "tool_events": tools, "usage": res.get("usage") or {},
            "latency_s": round(lat, 1), "exit_code": p.returncode, "status_cli": res.get("status"),
            "errors": ([res.get("error")] if res.get("error") else []) + ([p.stderr[-300:]] if p.returncode else [])}


def sched_items(suites=None) -> list[dict]:
    suites = suites or _suites()
    return sorted(suites[SCHED_SUITE].items(SPLIT), key=lambda it: hashlib.sha256(it["item_id"].encode()).hexdigest())


def sched_one(tag: str, suite, item: dict) -> dict:
    kind, model, effort, label = SCHED_RUNS[tag]
    path = OUT / tag / SCHED_SUITE / f"{item['item_id']}.json"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("status") != "quota_exhausted":  # a vendor quota stop is not an attempt: retried later
            return old
    if kind == "claude-code":
        raise ValueError("claude-code rows are produced by subagents: use sched-export-cc / sched-import-cc")
    prompt = prompt_for(suite, item)
    rec = {"tag": tag, "vendor": kind, "model": model, "effort": effort, "label": label, "suite": SCHED_SUITE,
           "split": SPLIT, "item_id": item["item_id"], "prompt_chars": len(prompt),
           "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()[:16],
           "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        rec.update(_codex_any(prompt, model, effort) if kind == "codex" else _agy_stdin(prompt, model))
        rec["status"] = "ok" if rec["raw_output"] else ("quota_exhausted" if is_quota_stop(rec) else "error")
    except subprocess.TimeoutExpired:
        rec.update({"status": "timeout", "raw_output": "", "tool_events": [], "errors": [f"timeout {TIMEOUT_S}s"]})
    except Exception as e:  # noqa: BLE001 - kept as a failure
        rec.update({"status": "error", "raw_output": "", "tool_events": [], "errors": [f"{type(e).__name__}: {e}"]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    return rec


QUOTA_MARKERS = ("quota reached", "resource_exhausted", "usage limit", "try again at")


def is_quota_stop(rec: dict) -> bool:
    """A vendor quota / usage-limit stop with no model output: not an attempt (amendment 5), retried later."""
    if rec.get("raw_output"):
        return False
    text = " ".join(map(str, rec.get("errors") or [])).lower()
    return any(m in text for m in QUOTA_MARKERS)


def relabel_quota_stops(tag: str) -> int:
    """Amendment 6: records written as status "error" that are vendor quota stops (no output, quota message in the
    CLI's own error) become "quota_exhausted"; a tool_events entry "error_message" (a CLI error step, not a tool
    call) moves to error_events. Raw fields are kept and the change is noted in the record."""
    n = 0
    for p in (OUT / tag / SCHED_SUITE).glob("*.json"):
        rec = json.loads(p.read_text(encoding="utf-8"))
        changed = False
        te = rec.get("tool_events") or []
        if "error_message" in te:
            rec["tool_events"] = [t for t in te if t != "error_message"]
            rec["error_events"] = ["error_message"]
            changed = True
        if rec.get("status") == "error" and is_quota_stop(rec):
            rec["status"] = "quota_exhausted"
            rec["relabelled"] = "amendment 6: vendor quota stop (error -> quota_exhausted), not an attempt"
            n += 1
            changed = True
        if changed:
            p.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    return n


def cmd_sched_export_cc(tag: str, d: str) -> None:
    """One prompt file per item without a record (official prompt incl. guard line, as for every SCHED row)."""
    suites = _suites()
    pd = Path(d) / "prompts"
    (Path(d) / "answers").mkdir(parents=True, exist_ok=True)
    pd.mkdir(parents=True, exist_ok=True)
    n = 0
    for it in sched_items(suites):
        if (OUT / tag / SCHED_SUITE / f"{it['item_id']}.json").exists():
            continue
        (pd / f"{it['item_id']}.txt").write_text(prompt_for(suites[SCHED_SUITE], it), encoding="utf-8")
        n += 1
    print(f"{n} prompts -> {pd}")


def cmd_sched_import_cc(tag: str, d: str) -> None:
    """Answer files written by the subagents -> records (missing answer file = no record, item not yet run)."""
    kind, model, effort, label = SCHED_RUNS[tag]
    suites = _suites()
    n = 0
    for it in sched_items(suites):
        a = Path(d) / "answers" / f"{it['item_id']}.txt"
        if not a.exists():
            continue
        prompt = prompt_for(suites[SCHED_SUITE], it)
        raw = a.read_text(encoding="utf-8").strip()
        rec = {"tag": tag, "vendor": kind, "model": model, "effort": effort, "label": label, "suite": SCHED_SUITE,
               "split": SPLIT, "item_id": it["item_id"], "prompt_chars": len(prompt),
               "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()[:16],
               "answer_written": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(a.stat().st_mtime)),
               "raw_output": raw, "tool_events": [], "latency_s": None, "status": "ok" if raw else "error",
               "protocol": "Claude Code subagent (model opus, effort medium), one fresh subagent per item; it read "
                           "its prompt file and wrote its answer file only; harness system prompt present"}
        path = OUT / tag / SCHED_SUITE / f"{it['item_id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        n += 1
    print(f"imported {n} answers for {tag}")

def cmd_sched(tag: str, jobs: int) -> None:
    suites = _suites()
    items = sched_items(suites)
    print(f"{tag}: {len(items)} SCHEDBench held-out items, {jobs} at a time", flush=True)
    done = 0
    with cf.ThreadPoolExecutor(jobs) as ex:
        futs = {ex.submit(sched_one, tag, suites[SCHED_SUITE], it): it["item_id"] for it in items}
        for f in cf.as_completed(futs):
            r = f.result()
            done += 1
            print(f"[{done}/{len(items)}] {tag} {futs[f]} {r['status']} {r.get('latency_s')}s"
                  + (f" TOOLS={r['tool_events']}" if r.get("tool_events") else ""), flush=True)


def cmd_sched_score() -> dict:
    suites = _suites()
    s = suites[SCHED_SUITE]
    items = sched_items(suites)
    table = {}
    for tag, (_, _, _, label) in list(SCHED_RUNS.items()) + [("criticalpath-v5", (None, None, None, "criticalpath-v5"))]:
        rows, tools, quota = [], 0, 0
        for it in items:
            if tag == "criticalpath-v5":
                try:
                    out = s.run_engine(it)
                except Exception:  # noqa: BLE001
                    out = None
            else:
                p = OUT / tag / SCHED_SUITE / f"{it['item_id']}.json"
                if not p.exists():
                    continue
                rec = json.loads(p.read_text(encoding="utf-8"))
                if rec.get("status") == "quota_exhausted":
                    quota += 1
                    continue
                tools += bool(rec.get("tool_events"))
                out = parse_for(s, rec.get("raw_output") or "") if rec.get("status") == "ok" else None
            sc = s.score(it, out)
            rows.append((it["item_id"], sc))
            if tag != "criticalpath-v5":
                rec["parsed_output"], rec["score"] = out, sc
                p.write_text(json.dumps(rec, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        if not rows:
            continue
        k = sum(bool(sc["correct"]) for _, sc in rows)
        feas = [sc.get("metrics", {}).get("feasible") for _, sc in rows]
        gaps = [sc.get("metrics", {}).get("gap") for _, sc in rows if sc.get("metrics", {}).get("gap") is not None]
        table[tag] = {"model": label, "n_planned": len(items), "n_attempted": len(rows), "correct": k,
                      "pct": round(100 * k / len(rows), 1), "wilson95": wilson(k, len(rows)),
                      "feasible": sum(bool(x) for x in feas), "mean_gap": (round(sum(gaps) / len(gaps), 4) if gaps else None),
                      "items_with_tool_use": tools, "not_attempted_quota": quota, "correct_means": "suite scorer 'correct' (see BENCHMARKS.md P2)"}
    (OUT / "summary_schedbench.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
    for tag, r in table.items():
        print(f"{tag:28s} correct {r['correct']:3d}/{r['n_attempted']:<3d} of {r['n_planned']} "
              f"[{r['wilson95'][0]}, {r['wilson95'][1]}] feasible {r['feasible']} mean_gap {r['mean_gap']} "
              f"tools={r['items_with_tool_use']}")
    return table


# ----------------------------------------------------------------------------- Claude subagents
def cmd_export_claude(batch: int) -> None:
    suites = _suites()
    todo = [(n, it) for n, items in sample(suites).items() for it in items
            if not _rec_path("claude", n, it["item_id"]).exists()]
    d = OUT / "claude_batches"
    d.mkdir(parents=True, exist_ok=True)
    for b in range(0, len(todo), batch):
        chunk = [{"suite": n, "item_id": it["item_id"], "prompt": prompt_for(suites[n], it)} for n, it in todo[b:b + batch]]
        (d / f"batch_{b // batch:02d}.json").write_text(json.dumps(chunk, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(todo)} items in {((len(todo) - 1) // batch) + 1 if todo else 0} batches -> {d}")


def cmd_import_claude(path: str, batch_meta: str = "", tool_uses: int | None = None) -> None:
    """Protocol reads of the agent's own batch file and the one Write are not 'tool use' for the answer; the
    reported total is stored as `tool_uses_reported` so a reader can check it."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    for r in rows:
        rec = {"vendor": "claude", **VENDORS["claude"], "suite": r["suite"], "split": SPLIT, "item_id": r["item_id"],
               "raw_output": r.get("answer") or "", "tool_events": r.get("tool_events") or [],
               "status": "ok" if r.get("answer") else "error", "batch": batch_meta or Path(path).stem,
               "tool_uses_reported": tool_uses,
               "protocol": "Claude Code general-purpose subagent, batched items, harness system prompt present"}
        p = _rec_path("claude", r["suite"], r["item_id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"imported {len(rows)} answers from {path}")


# ----------------------------------------------------------------------------- scoring
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / den
    return (round(100 * (c - h), 1), round(100 * (c + h), 1))


def normalise_p3(text: str) -> str:
    """Post-hoc FORMAT normalisation for Natural Plan answers (diagnostic only; the primary score is official)."""
    import re

    t = re.sub(r"\s*[–—-]\s*", " - ", text or "")
    m = re.findall(r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+(\d{1,2}:\d{2}) - (\d{1,2}:\d{2})", t)
    if not m:
        return text
    d, a, b = m[-1]
    return f"Here is the proposed time: {d}, {a} - {b}"


_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                             "nov", "dec"])}


def normalise_p1(text: str) -> str:
    """Post-hoc EXTRACTION diagnostic for TCP: our official-path extractor reads only ISO stamps and takes the last
    one. Here: also read 'Month D, YYYY[ at H:MM AM/PM]', and prefer a date in the first sentence (where models put
    the final answer), else the last. Returns an ISO stamp string for tcp.score_answer, or the text unchanged."""
    import re

    t = (text or "").replace("*", "")
    pat = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?|"
                     r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})"
                     r"(?:,?\s*(?:at\s+)?(\d{1,2}):(\d{2})\s*([AaPp][Mm])?)?")

    def iso(m):
        if m.group(1):
            y, mo, d, h, mi, ap = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), None
        else:
            mo, d, y = _MONTHS[m.group(6).lower()[:3]], m.group(7), m.group(8)
            h, mi, ap = m.group(9), m.group(10), m.group(11)
        s = f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
        if h is not None:
            hh = int(h) % 12 + (12 if (ap or "").lower() == "pm" else 0) if ap else int(h)
            s += f" {hh:02d}:{int(mi):02d}"
        return s

    first = re.split(r"(?<=[.!?])\s|\n", t.strip(), maxsplit=1)[0]
    ms = list(pat.finditer(first)) or list(pat.finditer(t))
    if not ms:
        return text
    return iso(ms[0] if pat.search(first) else ms[-1])


def cmd_score() -> dict:
    suites = _suites()
    smp = sample(suites)
    table = {}
    for vendor in VENDORS:
        for name, items in smp.items():
            k = att = tools = 0
            for it in items:
                p = _rec_path(vendor, name, it["item_id"])
                if not p.exists():
                    continue
                rec = json.loads(p.read_text(encoding="utf-8"))
                att += 1
                tools += bool(rec.get("tool_events"))
                out = parse_for(suites[name], rec.get("raw_output") or "") if rec.get("status") == "ok" else None
                s = suites[name].score(it, out)
                rec["parsed_output"], rec["score"] = out, s
                p.write_text(json.dumps(rec, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
                k += bool(s["correct"])
            if att:
                table[f"{vendor}/{name}"] = {"model": VENDORS[vendor]["label"], "suite": name, "n_planned": len(items),
                                             "n_attempted": att, "correct": k, "pct": round(100 * k / att, 1),
                                             "wilson95": wilson(k, att), "items_with_tool_use": tools}
                norm = {"p3": (normalise_p3, "dashes -> ' - ', last 'Day, H:MM - H:MM' prefixed with "
                                             "'Here is the proposed time: '"),
                        "p1": (normalise_p1, "also read 'Month D, YYYY[ at H:MM AM/PM]'; prefer the first sentence's "
                                             "date, else the last")}.get(name)
                if norm:  # POST-HOC diagnostic (added after seeing results): answer format only, same for all rows
                    k2 = 0
                    for it in items:
                        p = _rec_path(vendor, name, it["item_id"])
                        if p.exists():
                            rec = json.loads(p.read_text(encoding="utf-8"))
                            out2 = parse_for(suites[name], norm[0](rec.get("raw_output") or ""))
                            k2 += bool(suites[name].score(it, out2)["correct"])
                    table[f"{vendor}/{name}"]["format_normalised_posthoc"] = {
                        "correct": k2, "pct": round(100 * k2 / att, 1), "wilson95": wilson(k2, att), "rule": norm[1]}
    # same items through the engine and the reference (oracle) answers, same scorers
    for label, fn_name in (("criticalpath-v5", "run_engine"), ("oracle", "oracle_output")):
        for name, items in smp.items():
            s_ = suites[name]
            if fn_name == "oracle_output" and getattr(s_, "oracle_available", True) is False:
                continue
            k = att = 0
            for it in items:
                try:
                    out = getattr(s_, fn_name)(it)
                except Exception:  # noqa: BLE001 - an engine error is a failure
                    out = None
                att += 1
                k += bool(s_.score(it, out)["correct"])
            note = {"p1": " (gold-structure diagnostic, not end-to-end)"}.get(name, "") if label != "oracle" else ""
            table[f"{label}/{name}"] = {"model": label + note, "suite": name, "n_planned": len(items),
                                        "n_attempted": att, "correct": k, "pct": round(100 * k / att, 1),
                                        "wilson95": wilson(k, att), "items_with_tool_use": 0}
    (OUT / "summary.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
    for key, r in table.items():
        fn = r.get("format_normalised_posthoc")
        print(f"{key:18s} {r['correct']:3d}/{r['n_attempted']:<3d} of {r['n_planned']:<3d} {r['pct']:5.1f}% "
              f"[{r['wilson95'][0]}, {r['wilson95'][1]}] tools={r['items_with_tool_use']}  {r['model']}"
              + (f"  | format-normalised (post hoc) {fn['correct']}/{r['n_attempted']}" if fn else ""))
    return table


def cmd_plan() -> None:
    smp = sample()
    OUT.mkdir(parents=True, exist_ok=True)
    ids = {n: [it["item_id"] for it in items] for n, items in smp.items()}
    (OUT / "sample.json").write_text(json.dumps({"split": SPLIT, "rule": "sha256(item_id) order, first N",
                                                  "items": ids}, indent=1), encoding="utf-8")
    print(json.dumps({n: len(v) for n, v in ids.items()}))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    r = sub.add_parser("run")
    r.add_argument("--vendor", choices=sorted(CALLS), required=True)
    r.add_argument("--jobs", type=int, default=4)
    e = sub.add_parser("export-claude")
    e.add_argument("--batch", type=int, default=25)
    i = sub.add_parser("import-claude")
    i.add_argument("file")
    i.add_argument("--tool-uses", type=int, default=None)
    sub.add_parser("score")
    sr = sub.add_parser("sched")
    sr.add_argument("--tag", choices=sorted(SCHED_RUNS), required=True)
    sr.add_argument("--jobs", type=int, default=4)
    sub.add_parser("sched-score")
    for nm in ("sched-export-cc", "sched-import-cc"):
        x = sub.add_parser(nm)
        x.add_argument("--tag", default="cc-claude-opus-5-5-medium")
        x.add_argument("--dir", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "sched-export-cc":
        return cmd_sched_export_cc(a.tag, a.dir)
    if a.cmd == "sched-import-cc":
        return cmd_sched_import_cc(a.tag, a.dir)
    if a.cmd == "sched":
        return cmd_sched(a.tag, a.jobs)
    if a.cmd == "sched-score":
        return cmd_sched_score()
    if a.cmd == "plan":
        cmd_plan()
    elif a.cmd == "run":
        cmd_run(a.vendor, a.jobs)
    elif a.cmd == "export-claude":
        cmd_export_claude(a.batch)
    elif a.cmd == "import-claude":
        cmd_import_claude(a.file, tool_uses=a.tool_uses)
    else:
        cmd_score()


if __name__ == "__main__":
    main()
