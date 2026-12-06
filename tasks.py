"""Windows-friendly task runner (same targets as the Makefile; no make needed).

    python tasks.py setup         # .venv + pip install -e .[dev]
    python tasks.py check         # the gate: imports, independence rules, pytest, demo verification
    python tasks.py demo          # writes out/decision_card.html
    python tasks.py demo-verify   # re-derives every DEMO_SPEC number (exit 0/1)
    python tasks.py mcp           # MCP server on stdio (for an agent host; Ctrl+C to stop)
    python tasks.py mcp-client    # spawns the MCP server as another agent would and calls its tools
    python tasks.py bench-smoke   # bench.run smoke run, if the harness is built
    python tasks.py report        # bench.report, if the harness is built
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
    return sh(str(venv_python()), "-m", "pip", "install", "-e", ".[dev]", *extra)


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


def bench_smoke(extra: list[str]) -> int:
    return _bench("run", ["--smoke"], extra)


def report(extra: list[str]) -> int:
    return _bench("report", [], extra)


TASKS = {
    "setup": setup, "check": check, "demo": demo, "demo-verify": demo_verify, "mcp": mcp,
    "mcp-client": mcp_client, "bench-smoke": bench_smoke, "report": report,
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
