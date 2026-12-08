"""The human approval channel (audit finding F-1).

No agent-accessible tool may grant a consequential-action approval. Approvals reach a job only through:
  * the CLI:  python -m cpath.cli approve <job_id> <plan_hash>   (shows the plan, asks the human to type the
    hash prefix; `--yes` exists for tests and the scripted demo only and is recorded as a SIMULATED human), or
  * the local API: POST /jobs/{job_id}/approve with header X-Human-Token (cpath/api.py, bound to 127.0.0.1).

Both channels read a local secret, the *human token*, from var/human_token (created on first use with
user-only permissions where the OS allows it). The token never leaves this module's callers: no MCP tool and
no API read endpoint returns it. Each approval event a human channel writes carries an HMAC of the approval
under that token (`sig`), so a job run with `signed_approvals_only()` (every MCP-driven run) ignores any
approval that did not come through a human channel, even one written straight into the job's event log.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal, Optional

from cpath.project import ROOT
from cpath.runtime.approvals import ApprovalBinding, BoundApproval

TOKEN_ENV = "CPATH_HUMAN_TOKEN_FILE"  # override the token location (tests); never an MCP parameter
CHANNELS = {"cli", "cli:simulated", "api", "web"}  # web = the UI with a human session (cpath.api)

MissionChannel = Literal["api", "web", "cli"]


@dataclass(frozen=True)
class _MissionHuman:
    who: str
    channel: MissionChannel
    mission_id: str
    approval_id: str | None
    plan_hash_prefix: str


_mission_human: ContextVar[_MissionHuman | None] = ContextVar("mission_human", default=None)


@contextmanager
def _verified_mission_human(who: str, channel: MissionChannel, mission_id: str, *, approval_id: str | None = None,
                            plan_hash_prefix: str = "") -> Iterator[None]:
    """Used at the authenticated HTTP or interactive CLI boundary, within the service call."""
    reset = _mission_human.set(_MissionHuman(who, channel, mission_id, approval_id, plan_hash_prefix))
    try:
        yield
    finally:
        _mission_human.reset(reset)


def _require_mission_actor(who: str, mission_id: str) -> _MissionHuman:
    actor = _mission_human.get()
    if actor is None or actor.who != who or actor.mission_id != mission_id:
        raise PermissionError("a verified human channel is required")
    return actor


def require_mission_human(who: str, mission_id: str, *, approval_id: str | None = None) -> MissionChannel:
    actor = _require_mission_actor(who, mission_id)
    if actor.approval_id != approval_id:
        raise PermissionError("the verified human channel does not authorize this operation")
    return actor.channel


def _bound_signature(token: str, fields: dict) -> str:
    message = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(token.encode("utf-8"), b"cpath:mission-approval:v1\x00" + message, hashlib.sha256).hexdigest()


def sign_bound_approval(binding: ApprovalBinding, approval_id: str, who: str, day: int) -> BoundApproval:
    """Sign the server-owned current binding, inside the authenticated service call."""
    actor = _require_mission_actor(who, binding.mission_id)
    if actor.approval_id != approval_id:
        raise PermissionError("the human approval request does not confirm this approval ID")
    if resolve_hash(actor.plan_hash_prefix, binding.plan_hash) is None:
        raise ValueError("the confirmed prefix does not match the current plan hash")
    if day > binding.expires_day:
        raise ValueError("cannot grant an expired approval")
    fields = {"id": approval_id, "binding": binding.model_dump(mode="json"), "approved_by": who,
              "role": "human", "channel": actor.channel, "day": day}
    return BoundApproval.model_validate({**fields, "signature": _bound_signature(ensure_token(), fields)})


def verify_bound_signature(approval: BoundApproval) -> bool:
    """Verify inside the credential boundary. Callers receive only a yes/no result."""
    token = read_token()
    if not token:
        return False
    fields = approval.model_dump(mode="json", exclude={"signature", "status", "reason"})
    return hmac.compare_digest(_bound_signature(token, fields), approval.signature)


def token_path() -> Path:
    p = os.environ.get(TOKEN_ENV)
    return Path(p) if p else ROOT / "var" / "human_token"


def _restrict_to_user(path: Path) -> str:
    """Best effort: make the token file readable by the current user only. Returns what was done."""
    if os.name != "nt":
        os.chmod(path, 0o600)
        return "mode 0600"
    user = os.environ.get("USERNAME")
    if not user:
        return "inherited directory ACL (USERNAME unknown)"
    who = f"{os.environ['USERDOMAIN']}\\{user}" if os.environ.get("USERDOMAIN") else user
    try:
        r = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:F"],
                           capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            return f"ACL: {who} only"
        return f"inherited directory ACL (icacls exit {r.returncode})"
    except (OSError, subprocess.SubprocessError) as e:
        return f"inherited directory ACL ({type(e).__name__})"


def ensure_token(path: Optional[Path] = None) -> str:
    """Return the local human token, creating it (user-only permissions where possible) on first use."""
    path = Path(path) if path else token_path()
    if path.exists():
        tok = path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    path.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # created concurrently: use that one
        return path.read_text(encoding="utf-8").strip()
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok)
    _restrict_to_user(path)
    return tok


def read_token(path: Optional[Path] = None) -> Optional[str]:
    path = Path(path) if path else token_path()
    try:
        tok = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return tok or None


def check_token(presented: Optional[str], path: Optional[Path] = None) -> bool:
    """Constant-time comparison of a presented token with the local one. No token file => nothing matches."""
    real = read_token(path)
    if not real or not presented:
        return False
    return hmac.compare_digest(real.encode("utf-8"), presented.encode("utf-8"))


def _message(job_id: str, action_id: str, plan_hash: str, approved_by: str, day: int, channel: str) -> bytes:
    return json.dumps({"job_id": job_id, "action_id": action_id, "plan_hash": plan_hash,
                       "approved_by": approved_by, "day": int(day), "channel": channel},
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign(token: str, job_id: str, action_id: str, plan_hash: str, approved_by: str, day: int, channel: str) -> str:
    return hmac.new(token.encode("utf-8"), _message(job_id, action_id, plan_hash, approved_by, day, channel),
                    hashlib.sha256).hexdigest()


def verify_payload(job_id: str, day: int, payload: dict, path: Optional[Path] = None) -> tuple[bool, str]:
    """Is this approval_given payload signed by a human channel? -> (ok, reason)."""
    sig = payload.get("sig")
    channel = payload.get("channel", "")
    if not sig:
        return False, "approval did not come through a human channel (no signature)"
    if channel not in CHANNELS:
        return False, f"unknown approval channel {channel!r}"
    tok = read_token(path)
    if not tok:
        return False, "no local human token: cannot verify the approval"
    want = sign(tok, job_id, payload.get("action_id", "*"), payload.get("plan_hash", ""),
                payload.get("approved_by", ""), day, channel)
    if not hmac.compare_digest(want, str(sig)):
        return False, "approval signature does not verify (forged or altered)"
    return True, "signed by the local human channel " + channel


def approval_payload(job_id: str, plan_hash: str, approved_by: str, day: int, channel: str,
                     action_id: str = "*", token: Optional[str] = None) -> dict:
    """The approval_given payload a human channel writes (signed with the local human token)."""
    if channel not in CHANNELS:
        raise ValueError(f"unknown approval channel {channel!r}")
    tok = token or ensure_token()
    return {"action_id": action_id, "plan_hash": plan_hash, "approved_by": approved_by, "channel": channel,
            "simulated_human": channel == "cli:simulated",
            "sig": sign(tok, job_id, action_id, plan_hash, approved_by, day, channel)}


def is_interactive() -> bool:
    return bool(getattr(sys.stdin, "isatty", lambda: False)())


def resolve_hash(given: str, current: str) -> Optional[str]:
    """The full current plan hash if `given` is it or an unambiguous prefix of it (>= 8 hex chars)."""
    g = (given or "").strip().lower()
    if current and (g == current or (len(g) >= 8 and current.startswith(g))):
        return current
    return None


def grant_approval(job_store: str, plan_hash: str, approved_by: str, channel: str, action_id: str = "*",
                   run: bool = True, project_path: Optional[str] = None) -> dict:
    """Record a human approval of the job's CURRENT plan (signed with the local human token) and, if `run`,
    resume the job so approved actions are dispatched. Called only by the CLI and the token-guarded API."""
    from cpath.runtime import service

    st, js = service.open_job(job_store)
    data = js.data or {}
    current = (data.get("plan") or {}).get("hash", "")
    full = resolve_hash(plan_hash, current)
    if full is None:
        return {"approved": False, "job_store": st.dir.name, "current_plan_hash": current,
                "reason": "plan_hash is not the job's current plan: nothing approved (review the current plan)"}
    day = int(data.get("today", 0))
    payload = approval_payload(js.job_id, full, approved_by, day, channel, action_id)
    ev = service.append_events(st, [{"kind": "approval_given", "day": day, "payload": payload}], day,
                               allow_human_only=True)[0]
    out = {"approved": True, "job_store": st.dir.name, "plan_hash": full, "action_id": action_id,
           "approved_by": approved_by, "channel": channel, "simulated_human": channel == "cli:simulated",
           "event_seq": ev.seq}
    if run:
        out["job"] = service.resume(job_store, project_path, signed_only=True)
    return out


def stage_approval(job_store: str, plan_hash: str, approved_by: str, channel: str, action_id: str = "*") -> dict:
    """Record a human approval of the job's CURRENT plan WITHOUT dispatching (the web/API path). The signed
    approval is held, bound to the plan hash, until the explicit dispatch step (service.advance) delivers it to
    the job; evidence that changes the plan before then invalidates it (service.inject_event)."""
    from cpath.runtime import service

    st, js = service.open_job(job_store)
    data = js.data or {}
    current = (data.get("plan") or {}).get("hash", "")
    full = resolve_hash(plan_hash, current)
    if full is None:
        return {"approved": False, "job_store": st.dir.name, "current_plan_hash": current,
                "reason": "plan_hash is not the job's current plan: nothing approved (review the current plan)"}
    day = int(data.get("today", 0))
    payload = approval_payload(js.job_id, full, approved_by, day, channel, action_id)
    staged = list(st.get_meta(service.STAGED_KEY) or [])
    rec = {"id": len(staged) + 1, "day": day, "payload": payload, "status": "staged", "reason": None}
    st.set_meta(service.STAGED_KEY, staged + [rec])
    return {"approved": True, "job_store": st.dir.name, "plan_hash": full, "action_id": action_id,
            "approved_by": approved_by, "channel": channel, "simulated_human": channel == "cli:simulated",
            "event_seq": 0, "staged_id": rec["id"], "dispatch": "pending"}

