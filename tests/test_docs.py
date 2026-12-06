"""Docs that are generated from code stay in sync with the code."""
from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _tasks():
    spec = importlib.util.spec_from_file_location("cpath_tasks", REPO / "tasks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_readme_mcp_tool_block_matches_the_server():
    tasks = _tasks()
    text = (REPO / "README.md").read_text(encoding="utf-8")
    assert tasks.BEGIN in text and tasks.END in text
    current = tasks.BEGIN + text.split(tasks.BEGIN, 1)[1].split(tasks.END, 1)[0] + tasks.END
    assert current == tasks.registry_block(), "README registry block is stale: run `python tasks.py docs`"


def test_readme_links_resolve():
    text = (REPO / "README.md").read_text(encoding="utf-8")
    for target in ["ARCHITECTURE.md", "CONTRACT.md", "INTERFACES.md", "DEMO_SPEC.md", "BENCHMARKS.md",
                   "LIMITATIONS.md", "RESEARCH.md", "VIDEO_SCRIPT.md", "STATUS.md", "orchestration/PLAN.md",
                   "examples/mcp_client.py", "examples/mcp_config.json", "tasks.py", "Makefile"]:
        assert f"]({target})" in text, f"README does not link {target}"
        assert (REPO / target).exists(), f"README links {target}, which does not exist"
