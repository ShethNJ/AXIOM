"""Execute scheduling calculations in a separately provisioned, offline Docker image."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Thread
import uuid

from bench.v6_eval.budget import Pending

IMAGE_ENV = "CPATH_EVAL_SANDBOX_IMAGE"
OUTPUT_BYTES = 16_384
DRIVER = """
import json
import sys
payload = json.load(sys.stdin)
exec(compile(payload["code"], "<calculation>", "exec"), {"data": payload["data"]})
"""


class DockerPython:
    def __init__(self, image: str | None = None, *, workspace: Path):
        self.image = image or os.environ.get(IMAGE_ENV, "")
        self.docker = shutil.which("docker")
        self.workspace = workspace

    @staticmethod
    def cleanup(workspace: Path) -> None:
        marker = workspace / "docker-container"
        if marker.is_file() and (docker := shutil.which("docker")):
            name = marker.read_text(encoding="ascii")
            if re.fullmatch(r"cpath-eval-[0-9a-f]{32}", name):
                try:
                    subprocess.run([docker, "rm", "-f", name], capture_output=True, timeout=5, check=False)
                except subprocess.TimeoutExpired:
                    return
            marker.unlink(missing_ok=True)

    def check(self) -> None:
        if not self.docker or not re.fullmatch(r"[A-Za-z0-9._:/-]+@sha256:[0-9a-f]{64}", self.image):
            raise Pending("offline Docker sandbox with a pinned OR-Tools image unavailable")

    def __call__(self, code: str, data: dict, timeout_s: float) -> dict:
        self.check()
        payload = json.dumps({"code": code, "data": data}).encode()
        if len(payload) > 1_048_576:
            return {"ok": False, "error": "calculation input exceeds 1 MiB"}
        assert self.docker is not None
        name = "cpath-eval-" + uuid.uuid4().hex
        marker = self.workspace / "docker-container"
        marker.write_text(name, encoding="ascii")
        argv = [
            self.docker, "run", "--rm", "--name", name, "--pull", "never", "--network", "none",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--cpus", "1", "--memory", "512m", "--memory-swap", "512m", "--pids-limit", "64",
            "--log-driver", "none", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m",
            "-i", self.image, "python", "-I", "-B", "-c", DRIVER,
        ]
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert proc.stdin is not None and proc.stdout is not None
        stdin, stdout = proc.stdin, proc.stdout
        output = bytearray()
        truncated = False

        def send() -> None:
            try:
                with stdin:
                    stdin.write(payload)
            except BrokenPipeError:
                pass

        def drain() -> None:
            nonlocal truncated
            with stdout:
                while chunk := stdout.read(4096):
                    space = OUTPUT_BYTES - len(output)
                    truncated |= len(chunk) > space
                    output.extend(chunk[:space])

        workers = [Thread(target=send, daemon=True), Thread(target=drain, daemon=True)]
        for worker in workers:
            worker.start()
        try:
            proc.wait(timeout=min(timeout_s, 30))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            self.cleanup(self.workspace)
            return {"ok": False, "error": "calculation timed out"}
        finally:
            for worker in workers:
                worker.join()
        if proc.returncode == 125:  # Docker could not start the container
            raise Pending("offline Docker sandbox could not start")
        marker.unlink(missing_ok=True)
        return {"ok": proc.returncode == 0, "stdout": output.decode(errors="replace"), "truncated": truncated}
