"""Release hygiene: credentials, runtime state, private traces and held-out answers never ship; a credential-like
string aborts the build; the archive carries a manifest."""
from __future__ import annotations

import json
import zipfile

from cpath import release


def test_exclusions_cover_credentials_state_and_answers():
    for rel in ("var/human_token", "var/missions/M-1/mission.json", ".git/config", ".claude/settings.json",
                "results/v6/x/agent_state/a.json", "data/c7/heldout/truth/c7-heldout-0001.json", "cli_codex.log",
                ".env", "keys/server.pem", "bench/x/answers.jsonl", "a/__pycache__/m.pyc", "data/c7/sealed/x.json"):
        assert release.excluded(rel), rel
    for rel in ("cpath/v6/conductor.py", "README.md", "data/c7/heldout/instances/c7-heldout-0001.json",
                "results/v6/c7-heldout-frozen-v1/report.json"):
        assert release.excluded(rel) is None, rel


def test_secret_scan_aborts_and_clean_build_has_manifest(tmp_path):
    (tmp_path / "ok.py").write_text("print('hello')\n", encoding="utf-8")
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "human_token").write_text("f" * 64, encoding="utf-8")
    (tmp_path / "leak.txt").write_text("key = sk-ant-" + "a" * 40, encoding="utf-8")
    bad = release.build(tmp_path / "bad.zip", tmp_path, ["ok.py", "var/human_token", "leak.txt"])
    assert not bad["ok"] and bad["findings"][0]["path"] == "leak.txt" and not (tmp_path / "bad.zip").exists()
    good = release.build(tmp_path / "good.zip", tmp_path, ["ok.py", "var/human_token"])
    assert good["ok"] and good["files"] == 1
    with zipfile.ZipFile(tmp_path / "good.zip") as z:
        names = z.namelist()
        assert "criticalpath/ok.py" in names and not any("human_token" in n for n in names)
        man = json.loads(z.read("criticalpath/RELEASE_MANIFEST.json"))
        assert man["files"][0]["path"] == "ok.py" and len(man["files"][0]["sha256"]) == 64
