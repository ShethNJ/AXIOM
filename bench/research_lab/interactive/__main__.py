"""Run the I1-I3 exporters and render their static snapshots.

    python -m bench.research_lab.interactive                 # full grids, JSON + figures + CSVs + manifest
    python -m bench.research_lab.interactive --only I2       # one view
    python -m bench.research_lab.interactive --no-figures    # JSON only
    python -m bench.research_lab.interactive --tiny --out DIR  # small grids into DIR (smoke test)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from bench.research_lab.interactive import common, decision, frontier, timeline

NAMES = {"I1": "frontier.json", "I2": "decision.json", "I3": "timeline.json"}


def build(fid: str, tiny: bool) -> dict:
    if fid == "I1":
        return frontier.export(targets=(0.9, 0.91) if tiny else frontier.DEFAULT_TARGETS,
                               rates=(20000.0,) if tiny else frontier.DEFAULT_RATES)
    if fid == "I2":
        return decision.export(grid=decision.TINY_GRID if tiny else decision.DEFAULT_GRID)
    return timeline.export()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="I1,I2,I3")
    ap.add_argument("--tiny", action="store_true")
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--out", type=Path, default=common.WEB_OUT)
    a = ap.parse_args(argv)
    ids = [x.strip().upper() for x in a.only.split(",") if x.strip()]
    paths = {}
    for fid in ids:
        t0 = time.perf_counter()
        d = build(fid, a.tiny)
        p = common.write_json(d, a.out / NAMES[fid])
        paths[fid] = p
        print(f"{fid}: wrote {p} in {time.perf_counter() - t0:.1f} s")
    if not a.no_figures:
        from bench.research_lab.interactive import snapshots

        entries = snapshots.render_all(paths)
        for e in entries:
            print(f"{e['id']}: {', '.join(e['files'])}; {e['data_csv']} ({e['n_rows']} rows)")
        manifest = a.out / "manifest.json"
        old = {}
        if manifest.exists():
            import json

            old = {e["id"]: e for e in json.loads(manifest.read_text(encoding="utf-8")).get("figures", [])}
        for e in entries:
            src = paths[e["id"]]
            old[e["id"]] = {"id": e["id"], "title": e["title"], "files": e["files"], "data_csv": e["data_csv"],
                            "json": common.rel(src),
                            "script": "bench/research_lab/interactive (python -m bench.research_lab.interactive)",
                            "sources": [{"path": common.rel(common.DEMO_PROJECT),
                                         "sha256": common.sha256_file(common.DEMO_PROJECT)},
                                        {"path": common.rel(src), "sha256": common.sha256_file(src)}],
                            "split_labels": [common.SPLIT],
                            "notes": [common.SYNTHETIC_NOTE, common.NAME_NOTE],
                            "git_commit": common.git_commit(), "generated_at": common.now_iso()}
        common.write_json({"figures": [old[k] for k in sorted(old)]}, manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
