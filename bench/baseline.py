"""Direct-prompt baseline: the model gets the SAME documents and the SAME question as every other agent, in one
prompt, and must answer with JSON. No tools, no engine. All calls go through cpath.llm (cache, REPLAY=1)."""
from __future__ import annotations

import json
import re
from typing import Optional

PROMPT_VERSION = "direct-v1"

TEMPLATE = """You are a construction scheduling analyst. Read the project documents below and answer the question.

{docs}

QUESTION
{question}"""


def build_prompt(docs: list[tuple[str, str]], question: str) -> str:
    body = "\n\n".join(f"=== DOCUMENT {name} ===\n{text.strip()}" for name, text in docs)
    return TEMPLATE.format(docs=body, question=question.strip())


def estimate_tokens(text: str) -> int:
    """Rough pre-call estimate (chars/4), used ONLY for dry-run budgeting and always labelled as an estimate."""
    return max(1, len(text) // 4)


def parse_answer(text: str) -> Optional[dict]:
    """Take the last JSON object in the reply (models sometimes reason first). None if nothing parses."""
    if not text:
        return None
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    cands = fenced or re.findall(r"\{[^{}]*(?:\[[^\[\]]*\][^{}]*)*\}", text, re.S)
    for c in reversed(cands):
        try:
            obj = json.loads(c)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None
