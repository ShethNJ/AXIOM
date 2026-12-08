"""The gate (replaces `make check` on Windows). Run: python check.py
1. Every module imports and plugins register.
2. Independence rule: nothing in gen/ or bench/oracle* imports cpath; cpath/engine/checker.py does not import the solver.
3. pytest.
4. Demo verification (if the demo project exists): every on-screen number re-derived.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
failures: list[str] = []


def rule(ok: bool, msg: str) -> None:
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


# 1. imports + registration
try:
    sys.path.insert(0, str(ROOT))
    from cpath import registry

    registry.load_plugins()
    rule(True, f"plugins load: analyzers={sorted(registry.ANALYZERS)} panels={[p.name for p in registry.PANELS]}")
except Exception as e:  # noqa: BLE001
    rule(False, f"plugins load: {e!r}")

# 2. independence rules
for path in list((ROOT / "gen").rglob("*.py")) + list((ROOT / "bench").glob("oracle*.py")):
    bad = re.search(r"^\s*(from|import)\s+cpath", path.read_text(encoding="utf-8"), re.M)
    rule(not bad, f"independence: {path.relative_to(ROOT)} does not import cpath")
try:  # sealed benchmark inputs (C7 held-out truth) are controller-only: never tracked in the shared repository
    import subprocess

    tracked = subprocess.run(["git", "ls-files", "data/c7/sealed"], cwd=ROOT, capture_output=True, text=True,
                             timeout=60).stdout.strip()
    rule(not tracked, "sealing: no C7 sealed file is tracked in git")
except (OSError, subprocess.SubprocessError) as e:
    rule(True, f"sealing: git unavailable ({type(e).__name__}); rule skipped")
chk = ROOT / "cpath" / "engine" / "checker.py"
if chk.exists():
    bad = re.search(r"^\s*(from|import)\s+cpath\.engine\.(stn|solver)", chk.read_text(encoding="utf-8"), re.M)
    rule(not bad, "independence: certificate checker does not import the solver")

# 3. tests
basetemp = ROOT / "var" / "pytest"  # repo-local: some Windows machines deny the default temp dir
basetemp.parent.mkdir(parents=True, exist_ok=True)  # var/ is gitignored, so a fresh clone does not have it
r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider",
                    f"--basetemp={basetemp}"], cwd=ROOT)
rule(r.returncode in (0, 5), "pytest")  # 5 = no tests collected

# 4. demo verification
if (ROOT / "demo" / "project_alpha" / "project.json").exists() and (ROOT / "cpath" / "demo.py").exists():
    r = subprocess.run([sys.executable, "-m", "cpath.demo", "--verify"], cwd=ROOT)
    rule(r.returncode == 0, "demo-verify")

print("\nCHECK " + ("GREEN" if not failures else f"RED ({len(failures)} failing)"))
sys.exit(1 if failures else 0)
