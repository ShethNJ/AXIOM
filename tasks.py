"""Windows-friendly task runner (same targets as the Makefile; no make needed).

    python tasks.py setup         # .venv + pip install -e .[dev]
    python tasks.py check         # the gate: imports, independence rules, pytest, demo verification
    python tasks.py demo          # writes out/decision_card.html
    python tasks.py demo-verify   # re-derives every DEMO_SPEC number (exit 0/1)
    python tasks.py mcp           # MCP server on stdio (for an agent host; Ctrl+C to stop)
    python tasks.py mcp-client    # spawns the MCP server as another agent would and calls its tools
    python tasks.py bench-smoke   # 3 CIB-C1 items, CriticalPath + oracle, no model calls (output in var/)
    python tasks.py report        # leaderboard of the smoke runs (`report --runs-dir results/runs` for committed runs)
    python tasks.py docs          # regenerate README's MCP-tool / registry block from the code (`docs --check`)
    python tasks.py list

Commands run with the repo's .venv interpreter when it exists, else the interpreter running this file.
Extra arguments after the target are passed through, e.g. `python tasks.py demo --crash-at 5`.
"""
from __future__ import annotations

import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def py() -> str:
    p = venv_python()
    return str(p) if p.exists() else sys.executable


def sh(*args: str) -> int:
    print("+ " + " ".join(args), flush=True)
    try:
        return subprocess.call(list(args), cwd=ROOT)
    except KeyboardInterrupt:
        return 130


def setup(extra: list[str]) -> int:
    if not venv_python().exists():
        print(f"+ create venv {VENV}", flush=True)
        venv.EnvBuilder(with_pip=True).create(VENV)
    rc = sh(str(venv_python()), "-m", "pip", "install", "--upgrade", "pip")
    if rc:
        return rc
    rc = sh(str(venv_python()), "-m", "pip", "install", "-e", ".[dev]", *extra)
    if rc == 0:
        return 0
    # Fallback: the commands in this repo run from the repo root (`python -m cpath...`), so the package itself
    # need not be installed; install the dependencies pyproject.toml declares (runtime + dev) instead.
    import tomllib

    proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    deps = list(proj.get("dependencies", [])) + list(proj.get("optional-dependencies", {}).get("dev", []))
    print(f"editable install failed (rc={rc}); installing the declared dependencies instead: {deps}", flush=True)
    return sh(str(venv_python()), "-m", "pip", "install", *deps, *extra)


def check(extra: list[str]) -> int:
    return sh(py(), "check.py", *extra)


def demo(extra: list[str]) -> int:
    return sh(py(), "-m", "cpath.demo", *extra)


def demo_verify(extra: list[str]) -> int:
    return sh(py(), "-m", "cpath.demo", "--verify", *extra)


def mcp(extra: list[str]) -> int:
    print("MCP server on stdio: this is meant to be launched by an agent host (see examples/mcp_config.json).",
          file=sys.stderr, flush=True)
    return sh(py(), "-m", "cpath.mcp_server", *extra)


def mcp_client(extra: list[str]) -> int:
    return sh(py(), "examples/mcp_client.py", *extra)


def _bench(module: str, default_args: list[str], extra: list[str]) -> int:
    if not (ROOT / "bench" / f"{module}.py").exists():
        print(f"bench.{module}: not built yet")
        return 0
    return sh(py(), "-m", f"bench.{module}", *(extra or default_args))


SMOKE_DIR = "var/bench-smoke"  # git-ignored: a smoke run never touches results/runs/


def bench_smoke(extra: list[str]) -> int:
    """3 CIB-C1 dev items, CriticalPath + oracle, no model calls (--dry-run records model rows as pending)."""
    return _bench("run", ["--suite", "cib-c1", "--models", "criticalpath-v5,oracle", "--split", "dev",
                          "--limit", "3", "--dry-run", "--out", SMOKE_DIR], extra)


def report(extra: list[str]) -> int:
    """Leaderboard from the smoke runs (pass e.g. `--runs-dir results/runs` for the committed runs)."""
    return _bench("report", ["--runs-dir", SMOKE_DIR, "--out", f"{SMOKE_DIR}/_report", "--no-charts"], extra)


# --------------------------------------------------------------------------- generated README block

BEGIN, END = "<!-- generated:registry begin (python tasks.py docs) -->", "<!-- generated:registry end -->"


def _first_sentence(text: str) -> str:
    t = " ".join((text or "").split())
    i = t.find(". ")
    return t if i < 0 else t[: i + 1]


def registry_block() -> str:
    """Markdown for the MCP tools and plug-in registries, read from the running code (never typed by hand)."""
    import asyncio

    sys.path.insert(0, str(ROOT))
    from cpath import mcp_server, registry

    server = mcp_server.build_server()  # also loads every plugin
    tools = sorted(asyncio.run(server.list_tools()), key=lambda t: t.name)
    lines = [BEGIN, "", "| MCP tool | What it does |", "| --- | --- |"]
    lines += [f"| `{t.name}` | {_first_sentence(t.description).replace('|', '/')} |" for t in tools]
    lines += ["", "| Registry | Registered now |", "| --- | --- |"]
    an = ", ".join(f"`{n}`" + (f" (needs {', '.join(sorted(a.needs))})" if a.needs else "")
                   for n, a in sorted(registry.ANALYZERS.items()))
    lines += [f"| Analyzers (each is also an MCP tool) | {an} |",
              f"| Primitive checkers | {', '.join(f'`{k}`' for k in sorted(registry.CHECKERS))} |",
              f"| Card panels (in order) | {', '.join(p.name for p in registry.PANELS)} |",
              f"| Event kinds | {', '.join(f'`{k}`' for k in registry.EVENT_KINDS)} |",
              f"| Bench suites | {', '.join(f'`{k}`' for k in sorted(registry.SUITES)) or 'none'} |",
              "", END]
    return "\n".join(lines)


def docs_inner(extra: list[str]) -> int:
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        print(f"README.md has no generated block markers ({BEGIN} ... {END})", file=sys.stderr)
        return 1
    head, rest = text.split(BEGIN, 1)
    tail = rest.split(END, 1)[1]
    new = head + registry_block() + tail
    if "--check" in extra:
        ok = new == text
        print("README registry block is " + ("up to date" if ok else "STALE: run `python tasks.py docs`"))
        return 0 if ok else 1
    readme.write_text(new, encoding="utf-8", newline="\n")
    print("README.md registry block regenerated")
    return 0


def docs(extra: list[str]) -> int:
    return sh(py(), "tasks.py", "_docs", *extra)


TASKS = {
    "setup": setup, "check": check, "demo": demo, "demo-verify": demo_verify, "mcp": mcp,
    "mcp-client": mcp_client, "bench-smoke": bench_smoke, "report": report, "docs": docs,
    "_docs": docs_inner,  # internal: runs under the venv interpreter
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("list", "-h", "--help", "help"):
        print(__doc__)
        return 0
    name, extra = argv[0], argv[1:]
    fn = TASKS.get(name)
    if fn is None:
        print(f"unknown task {name!r}; known: {', '.join(TASKS)}", file=sys.stderr)
        return 2
    return fn(extra)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
