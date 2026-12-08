"""Evaluation-only adapters. Subscription CLIs are not assumed to permit product integration."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from cpath.v6.interfaces import ModelRequest
from cpath.v6.providers import Completion, ProviderError
from cpath.v6.providers.http import KEY_ENV

EXECUTABLES = {"codex-cli": "codex", "claude-code": "claude", "antigravity": "agy"}


@dataclass(frozen=True)
class CLIProvider:
    vendor: str
    executable: str

    @classmethod
    def configured(cls, vendor: str) -> CLIProvider | None:
        if os.environ.get("CPATH_ALLOW_CLI_PROVIDERS") != "1":
            return None
        path = shutil.which(EXECUTABLES[vendor])
        if not path and vendor == "antigravity":
            installed = Path.home() / ".gemini" / "bin" / "agy.exe"
            if installed.is_file():
                path = str(installed)
        return cls(vendor, path) if path else None

    def complete(self, req: ModelRequest, cancel: Event) -> Completion:
        cmd = [self.executable]
        if self.vendor == "codex-cli":
            cmd += ["-a", "never", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
                    "--ephemeral", "--model", req.model, "-"]
        elif self.vendor == "claude-code":
            cmd += ["-p", "--output-format", "json", "--model", req.model, "--tools", "", "--max-turns", "1",
                    "--no-session-persistence", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
        else:
            cmd += ["--input-format", "stream-json", "--output-format", "stream-json", "--model", req.model,
                    "--sandbox", "-p="]
        prompt = ("Answer using only the supplied input. Do not use tools, files, or network access.\n\n" + req.prompt)
        if self.vendor == "antigravity":
            prompt = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
        excluded = {key for names in KEY_ENV.values() for key in names} | {"ANTHROPIC_AUTH_TOKEN"}
        env = {key: value for key, value in os.environ.items() if key not in excluded}
        deadline = time.monotonic() + req.timeout_s
        if cancel.is_set():
            raise ProviderError("cancelled")
        with tempfile.TemporaryDirectory(prefix="cpath-eval-") as cwd:
            with subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8") as process:
                pending = prompt
                while not cancel.is_set() and time.monotonic() < deadline:
                    try:
                        raw, _ = process.communicate(pending, timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        pending = None
                else:
                    process.kill()
                    process.communicate()
                    raise ProviderError("cancelled" if cancel.is_set() else "CLI timed out", may_charge=True)
        if process.returncode:
            raise ProviderError("evaluation CLI failed", may_charge=True)
        try:
            return self._parse(raw)
        except (ValueError, KeyError, TypeError):
            raise ProviderError("invalid evaluation CLI response", may_charge=True) from None

    def _parse(self, raw: str) -> Completion:
        if self.vendor == "claude-code":
            row = json.loads(raw)
            u = row.get("usage") or {}
            read, write = u.get("cache_read_input_tokens", 0), u.get("cache_creation_input_tokens", 0)
            tin = u.get("input_tokens")
            return Completion(row.get("result") or "", None if tin is None else tin + read + write,
                              u.get("output_tokens"), read, write, ok=not row.get("is_error"))
        text, usage = "", {}
        for line in raw.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if self.vendor == "codex-cli":
                item = event.get("item") or {}
                if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                    text = item.get("text") or ""
                if event.get("type") == "turn.completed":
                    usage = event.get("usage") or {}
            elif event.get("event") == "result":
                result = event.get("result") or {}
                text, usage = result.get("response") or "", result.get("usage") or {}
        thoughts = usage.get("thoughts_token_count") or 0
        output = usage.get("output_tokens", usage.get("candidates_token_count"))
        if self.vendor == "antigravity" and output is not None:
            output += thoughts
        return Completion(text, usage.get("input_tokens", usage.get("prompt_token_count")), output,
                          usage.get("cached_input_tokens", usage.get("cached_content_token_count")) or 0,
                          reasoning_tokens=thoughts, ok=bool(text))
