"""Tool-assisted baseline ("cheap model + Python sandbox, up to 15 steps, same documents"): DESIGN + guard.

Model-written code is untrusted and must NEVER run on the host. This module only runs if a real isolation
mechanism is available. On this machine (checked 2026-12-06) there is no `docker` on PATH, so `run_item` refuses
with SandboxUnavailable and bench/run.py records status "refused: no isolation available" (never a score).

Plan (to implement once docker exists):
  1. Image: python:3.12-slim + ortools + networkx, pinned by digest; built once, no network at run time.
  2. Per item: `docker run --rm --network none --read-only --memory 1g --cpus 1 --pids-limit 128
     --tmpfs /tmp:size=64m -v <item>/docs:/task/docs:ro --user 65534:65534` with a 30 s wall clock per step.
  3. Loop (max 15 steps): the model (through cpath.llm.call, so cached and costed) replies with either
     {"python": "..."} (executed in the container; stdout/stderr truncated to 4 KB and returned) or
     {"final": {...}} (the same JSON answer the direct baseline gives). Step 16 = failure "step budget".
  4. Every step's prompt, code, output, tokens and latency are stored in the run record's raw_output.
  5. Hidden answers are never mounted: only instances/<track>/<split>/<item>/docs and question.txt.
"""
from __future__ import annotations

import shutil


class SandboxUnavailable(RuntimeError):
    pass


def isolation_available() -> tuple[bool, str]:
    if shutil.which("docker"):
        return True, "docker"
    return False, "no docker on PATH; refusing to execute model-written code on the host"


def run_item(*args, **kwargs):
    ok, why = isolation_available()
    if not ok:
        raise SandboxUnavailable(why)
    raise SandboxUnavailable("docker found but the sandbox loop is not implemented yet (see module docstring); "
                             "refusing rather than running untrusted code without the reviewed container setup")
