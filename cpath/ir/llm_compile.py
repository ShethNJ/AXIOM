"""Optional model compiler: job text -> JobProgram through cpath.llm (the only door to a model), with the
JobProgram JSON schema as the required output, validated by pydantic and then by compile.typecheck.

DISABLED unless a model id is given (argument or env CPATH_COMPILE_MODEL); with no model configured, or no
provider / cached reply for it (llm.NotConfigured / llm.CacheMiss), it is reported as disabled and never
required: cpath.ir.compile.compile_job then uses the rule compiler alone.

Failure handling: an invalid reply (not JSON, schema error, typecheck problem) gets ONE retry with the error
appended to the prompt; a second failure raises NeedsHuman. The model's program is only ever used to
cross-check the rule compiler (compile_job): equal canonical programs -> accepted; different -> one clarifying
question for the user.
"""
from __future__ import annotations

import json
import os
from typing import Optional

from cpath.ir.compile import NeedsHuman, canonical, typecheck
from cpath.schemas import JobProgram, ProjectState

ENV = "CPATH_COMPILE_MODEL"
_last_status = {"enabled": False, "reason": "disabled: never called"}


def enabled(model: Optional[str] = None) -> tuple[bool, str]:
    m = model or os.environ.get(ENV)
    if not m:
        return False, f"model compiler disabled: no model configured (set {ENV}); rule compiler only"
    from cpath import llm

    if os.environ.get("REPLAY") != "1" and llm._vendor(m) not in llm._PROVIDERS:  # noqa: SLF001
        return False, f"model compiler disabled: no provider wired for {m} (cpath.llm); rule compiler only"
    return True, f"model compiler enabled: {m}"


def status(model: Optional[str] = None) -> dict:
    on, why = enabled(model)
    return {"enabled": on, "label": why}


def _project_summary(state: Optional[ProjectState]) -> dict:
    if state is None:
        return {}
    return {"day0_date": state.day0_date, "today": state.today,
            "milestones": [{"id": m.id, "name": m.name, "required_day": m.required_day} for m in state.milestones],
            "activities": [{"id": a.id, "package": a.package} for a in state.activities],
            "submittals": [{"id": s.id, "package": s.package} for s in state.submittals],
            "quotes": [{"id": q.id, "package": q.package} for q in state.quotes]}


def prompt(text: str, state: Optional[ProjectState], error: Optional[str] = None, hint: Optional[str] = None) -> str:
    schema = JobProgram.model_json_schema()
    parts = [
        "Compile the construction job below into ONE JSON object matching this JSON schema (JobProgram). "
        "Use only ids from the project. Days are integers counted from day0_date. Do not invent values: if a "
        "required value (a date, an amount, a milestone) is missing or a placeholder, reply with "
        '{"needs_human": "<reason>"} instead. Reply with JSON only.',
        "SCHEMA:\n" + json.dumps(schema, sort_keys=True),
        "PROJECT:\n" + json.dumps(_project_summary(state), sort_keys=True),
        "JOB:\n" + text,
    ]
    if hint:
        parts.append("NOTE: the rule compiler could not compile it: " + hint)
    if error:
        parts.append("YOUR PREVIOUS REPLY WAS REJECTED: " + error + "\nReply again with corrected JSON only.")
    return "\n\n".join(parts)


def _parse(reply: str, text: str, state: Optional[ProjectState], model: str) -> JobProgram:
    """-> JobProgram; raises ValueError(error for the retry) or NeedsHuman (the model said so)."""
    s = reply.strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[s.find("{"):]
    try:
        data = json.loads(s)
    except json.JSONDecodeError as e:
        raise ValueError(f"not JSON: {e}") from None
    if isinstance(data, dict) and "needs_human" in data:
        raise NeedsHuman(f"model compiler: {data['needs_human']}")
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    data = {**data, "raw_text": text, "compiler": model}
    data.setdefault("job_id", "llm")
    try:
        prog = JobProgram.model_validate(data)
    except Exception as e:  # noqa: BLE001 - pydantic ValidationError
        raise ValueError(f"schema: {e}") from None
    if state is not None:
        probs = typecheck(prog, state)
        if probs:
            raise ValueError("typecheck: " + "; ".join(probs))
    return prog


def compile_llm(text: str, state: Optional[ProjectState] = None, model: Optional[str] = None,
                hint: Optional[str] = None) -> JobProgram:
    """One call, one retry with the error, then NeedsHuman. Raises NeedsHuman if disabled."""
    on, why = enabled(model)
    if not on:
        raise NeedsHuman(why)
    from cpath import llm

    m = model or os.environ[ENV]
    error = None
    for _attempt in range(2):
        try:
            reply, _usage = llm.call(prompt(text, state, error, hint), m, temperature=0)
        except (llm.NotConfigured, llm.CacheMiss) as e:
            raise NeedsHuman(f"model compiler disabled: {e}") from None
        try:
            return _parse(reply, text, state, m)
        except ValueError as e:
            error = str(e)
    raise NeedsHuman(f"model compiler: reply rejected twice ({error})")


def _describe(p: Optional[JobProgram]) -> str:
    if p is None:
        return "(could not compile)"
    c = canonical(p)
    parts = [c["objective"]]
    for d in c["constraints"]:
        args = ", ".join(f"{k}={v}" for k, v in d.items() if k != "type")
        parts.append(f"{d['type']}({args})")
    if c["sub_jobs"]:
        parts.append(f"{len(c['sub_jobs'])} sub-jobs")
    return "; ".join(parts)


def clarifying_question(rules: Optional[JobProgram], model: Optional[JobProgram]) -> str:
    if rules is None:
        return f"Did you mean: {_describe(model)}? Please confirm or rephrase."
    return (f"Did you mean (a) {_describe(rules)} or (b) {_describe(model)}? Please pick one or rephrase.")
