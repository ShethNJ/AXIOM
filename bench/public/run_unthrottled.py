"""Run a bench module with this process opted out of Windows EcoQoS execution-speed throttling (H1).

Usage: python -m bench.public.run_unthrottled bench.public.schedbench_v2 run --split heldout ...

Why: on this machine a background-launched Python process is EcoQoS-throttled, which slows CP-SAT 15-40x, so a
5 s wall-clock budget buys about 0.3 s of solver work. The opt-out is process-level only (no system setting is
changed), is applied before the target module is imported, and is logged to stderr and to
results/schedbench_v2/_environment.jsonl. The target module, its scorer, split, budgets and arguments are passed
through unchanged. SCHEDBench v2 protocol Amendment 2 records this.
"""
from __future__ import annotations

import json
import runpy
import sys
import time
from pathlib import Path


def power_throttling_optout() -> dict:
    if sys.platform != "win32":
        return {"applied": False, "detail": "not Windows"}
    import ctypes
    from ctypes import wintypes

    class PPTS(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetProcessInformation.restype = wintypes.BOOL
    st = PPTS(1, 0x1, 0x0)  # version 1, control EXECUTION_SPEED, state 0 = not throttled
    ok = bool(k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st)))
    return {"applied": ok, "detail": "SetProcessInformation(ProcessPowerThrottling, EXECUTION_SPEED off) "
                                     + ("ok" if ok else f"failed, winerror {ctypes.get_last_error()}")}


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    target, args = sys.argv[1], sys.argv[2:]
    env = power_throttling_optout() | {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "target": target, "argv": args}
    print(f"[run_unthrottled] {json.dumps(env)}", file=sys.stderr, flush=True)
    log = Path(__file__).resolve().parents[2] / "results" / "schedbench_v2" / "_environment.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(env) + "\n")
    sys.argv = [target, *args]
    runpy.run_module(target, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
