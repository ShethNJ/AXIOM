"""Amendment 6: a vendor quota stop is not an attempt, and a CLI error step is not a tool call."""
import json

import bench.cli_models as C


def test_quota_stop_needs_no_output_and_a_quota_marker():
    assert C.is_quota_stop({"raw_output": "", "errors": ["Third-party quota reached ... RESOURCE_EXHAUSTED"]})
    assert C.is_quota_stop({"raw_output": "", "errors": ["You've hit your usage limit, try again at 3:45 AM"]})
    assert not C.is_quota_stop({"raw_output": "", "errors": ["timeout after 900 s"]})
    assert not C.is_quota_stop({"raw_output": "makespan 12", "errors": ["RESOURCE_EXHAUSTED"]})


def test_relabel_keeps_real_failures_and_moves_error_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "OUT", tmp_path)
    d = tmp_path / "t" / C.SCHED_SUITE
    d.mkdir(parents=True)
    quota = {"raw_output": "", "status": "error", "tool_events": ["error_message"], "errors": ["Quota reached"]}
    fail = {"raw_output": "", "status": "error", "tool_events": [], "errors": ["timeout"]}
    ok = {"raw_output": "x", "status": "ok", "tool_events": ["run_command"], "errors": []}
    for n, r in (("q", quota), ("f", fail), ("o", ok)):
        (d / f"{n}.json").write_text(json.dumps(r), encoding="utf-8")
    assert C.relabel_quota_stops("t") == 1
    q = json.loads((d / "q.json").read_text(encoding="utf-8"))
    assert q["status"] == "quota_exhausted" and q["tool_events"] == [] and q["error_events"] == ["error_message"]
    assert json.loads((d / "f.json").read_text(encoding="utf-8"))["status"] == "error"
    assert json.loads((d / "o.json").read_text(encoding="utf-8")) == ok
