"""Static guards for the web control tower (orchestration/UI_BRIEF.md rules 1 and 3). Owner: wUI-test.

1. No demo number is typed into a page or component: every figure must come from the API (or a replay fixture
   RECORDED from it). The forbidden list below was built from real recorded values: `python -m cpath.demo`
   (out/decision_card.html, 2026-12-06, commit 431254e) plus the analyzer Envelopes on Project Alpha, and the
   figures the brief names (DATA.md 0.325, 48,620). Test files and fixtures are ignored.
2. No token / CSRF / session value is written to localStorage, sessionStorage or document.cookie anywhere in
   web/src (the session is an HttpOnly cookie the server sets; the CSRF value lives in memory only).
3. Replay fixtures (web/public/replay, written only by `python -m cpath.api record`) carry no token, csrf or
   session value.
4. The MCP surface has no session / login / token / csrf tool (approval tools are already covered by
   tests/test_mcp.py::test_no_mcp_tool_can_grant_an_approval; not duplicated here).
"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SRC = WEB / "src"
REPLAY = WEB / "public" / "replay"

# --------------------------------------------------------------------------- 1. demo number literals

# Dollar amounts >= 1000 shown on the recorded decision card (DEMO_SPEC / DATA.md values included).
# Deliberately NOT listed: 1000, 1500, 2000, 2500, 3000, 9000 - round values that collide with timeouts,
# chart sizes and animation durations; the plan-level figures that matter are all listed.
USD = [1162, 1162.5, 2250, 3562, 3562.5, 4040, 7653.66, 7654, 7750, 8527.68, 8528,
       13000, 14693.66, 14694, 15008.75, 15009, 18000, 20000, 22000, 26000, 28500, 30000, 35596, 37500,
       40000, 46500, 48000, 48620, 48620.09, 50500, 52000, 55712, 56273.75, 56274, 56424, 57147.76, 57148,
       59500, 60035, 66000, 67062, 68500, 70000, 79000, 194000, 194308]

# Probabilities (>= 2 decimals) from the risk / ask / verify Envelopes and the card, as decimals ...
PROB = ["0.325", "0.3202", "0.3425", "0.6385", "0.6462", "0.6485", "0.743", "0.7475", "0.7595", "0.828",
        "0.838", "0.9475", "0.9488", "0.952", "0.964", "0.9645", "0.9439", "0.9435", "0.9019", "0.9082",
        "0.9484", "0.9125", "0.9085", "0.9446", "0.9505", "0.3126", "0.3111", "0.3294", "0.255", "0.745",
        "0.26125", "0.30125", "0.4375"]
# ... and as the one-decimal percentages the card prints (generic ones like 90.0% / 95% left out).
PCT = ["31.1", "31.3", "32.0", "32.5", "32.9", "34.2", "63.8", "64.8", "74.3", "74.8", "75.9", "82.8", "83.8",
       "90.2", "91.2", "94.3", "94.4", "94.8", "94.9", "95.2", "95.3", "96.4", "96.5"]

# Day counts on the card: earliest finish day 102 vs required day 95 (slip 7). As bare numeric literals in
# code they are forbidden for 102 / 109 / 105 (distinctive); 95 and 7 only next to the word "day(s)", because 95
# is also a legitimate reliability-target bound and 7 is everywhere.
DAY_LITERALS = ["102", "105", "109"]
DAY_CONTEXT = ["95", "97", "99", "102", "7"]


def _usd_patterns(v: float) -> list[str]:
    i = int(v)
    # multiples of 10,000 are also common millisecond values (staleTime: 30_000): only their money forms count
    forms = {f"{i:,}", f"${i}"} if i % 10000 == 0 else {str(i), f"{i:,}", f"{i:_}"}
    if v != i:
        forms |= {f"{v}", f"{v:,}"}
    return sorted(forms)


def _strip_strings_and_comments(src: str) -> str:
    """Remove // and /* */ comments and the CONTENT of '...', "..." and `...` literals (keeps JSX text)."""
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    src = re.sub(r"(?m)(^|[^:\\])//.*$", r"\1", src)
    return re.sub(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`", '""', src)


def _ui_files() -> list[Path]:
    out = []
    for base in (SRC / "pages", SRC / "components"):
        for p in base.rglob("*") if base.exists() else []:
            if p.suffix not in (".ts", ".tsx", ".js", ".jsx") or not p.is_file():
                continue
            rel = p.relative_to(SRC).as_posix()
            if re.search(r"\.(test|spec)\.[jt]sx?$", p.name) or re.search(r"(^|/)(__)?(fixtures?|mocks?)(__)?/", rel):
                continue
            out.append(p)
    return sorted(out)


def find_demo_literals(text: str) -> list[str]:
    """Every forbidden demo figure found in one source text (exposed for the self-test below)."""
    hits: list[str] = []
    num_edge_l, num_edge_r = r"(?<![\w.,])", r"(?![\w]|[.,]\d)"
    for v in USD:
        for f in _usd_patterns(v):
            if re.search(num_edge_l + re.escape(f) + num_edge_r, text):
                hits.append(f"${f}")
    for p in PROB:
        if re.search(r"(?<![\w.])" + re.escape(p) + r"(?!\d)", text):
            hits.append(p)
    for p in PCT:
        if re.search(r"(?<![\w.])" + re.escape(p) + r"\s*%", text):
            hits.append(p + "%")
    code = _strip_strings_and_comments(text)
    for d in DAY_LITERALS:
        if re.search(r"(?<![\w.$-])" + d + r"(?![\w.])", code):
            hits.append(f"day literal {d}")
    for d in DAY_CONTEXT:
        if re.search(r"\bday[\s:=_-]{0,3}" + d + r"\b|(?<![\w.])" + d + r"\s*(?:calendar\s+)?days?\b", text, re.I):
            hits.append(f"day count {d}")
    return hits


def test_demo_literal_detector_catches_known_figures():
    """Self-test: the guard must actually catch the figures, or a green result means nothing."""
    assert find_demo_literals("const cost = 13000;")
    assert find_demo_literals("<span>$13,000</span>")
    assert find_demo_literals("p = 0.325")
    assert find_demo_literals("value={48620.09}")
    assert find_demo_literals("<b>94.4%</b>")
    assert find_demo_literals("const earliest = 102;")
    assert find_demo_literals("required day 95")
    assert find_demo_literals("7 days late")
    assert find_demo_literals("<td>$30,000</td>")
    assert not find_demo_literals('className="opacity-95 w-102 z-[105]" staleTime: 30_000 delay={2000}')
    assert not find_demo_literals("const target = 0.95; min={50} max={99}")


def test_no_demo_number_literals_in_pages_or_components():
    files = _ui_files()
    assert files, "no page/component files found under web/src (scaffold missing?)"
    bad = {}
    for p in files:
        hits = find_demo_literals(p.read_text(encoding="utf-8"))
        if hits:
            bad[p.relative_to(ROOT).as_posix()] = hits
    assert not bad, f"demo numbers typed into the UI (must come from the API): {bad}"


# --------------------------------------------------------------------------- 2. no token in browser storage

SECRET_WORDS = r"token|csrf|xsrf|auth|secret|passw|credential|login|cookie|sid\b|session_?id|bearer"


def _src_files() -> list[Path]:
    return sorted(p for p in SRC.rglob("*") if p.is_file() and p.suffix in (".ts", ".tsx", ".js", ".jsx"))


def find_storage_writes(text: str) -> list[str]:
    hits = []
    code = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$", "", code)
    # setItem(<args>) on local/session storage (window./globalThis. prefixes included)
    for m in re.finditer(r"\b(localStorage|sessionStorage)\s*\.\s*setItem\s*\(([^;]*?)\)\s*[;\n]", code):
        if re.search(SECRET_WORDS, m.group(2), re.I):
            hits.append(m.group(0).strip())
    # property / index assignment: localStorage.x = ..., localStorage["x"] = ...
    for m in re.finditer(r"\b(localStorage|sessionStorage)\s*(\.\s*\w+|\[[^\]]+\])\s*=(?!=)([^;\n]*)", code):
        hits.append(m.group(0).strip())
    # the UI never writes cookies: the session cookie is HttpOnly and set by the server
    for m in re.finditer(r"\bdocument\s*\.\s*cookie\s*=(?!=)[^;\n]*", code):
        hits.append(m.group(0).strip())
    # a CSRF / token value must not be stashed in IndexedDB either
    for m in re.finditer(r"\bindexedDB\b[^;\n]*", code):
        if re.search(SECRET_WORDS, m.group(0), re.I):
            hits.append(m.group(0).strip())
    return hits


def test_storage_guard_detector():
    assert find_storage_writes('localStorage.setItem("cp_token", token);')
    assert find_storage_writes("sessionStorage.setItem(KEY, csrf);\n")
    assert find_storage_writes('window.localStorage["csrf"] = x;')
    assert find_storage_writes("document.cookie = `cp_human_session=${sid}`;")
    assert not find_storage_writes('sessionStorage.setItem(SESSION_KEY, "1");\n')  # the replay mode flag
    assert not find_storage_writes("const m = document.cookie.match(/cp_csrf=([^;]+)/);")


def test_no_token_written_to_browser_storage():
    files = _src_files()
    assert files
    bad = {p.relative_to(ROOT).as_posix(): h for p in files if (h := find_storage_writes(p.read_text(encoding="utf-8")))}
    assert not bad, f"token/csrf/session values written to browser storage: {bad}"


# --------------------------------------------------------------------------- 3. replay fixtures are clean

SECRET_KEYS = re.compile(r"^(x-)?(human_?)?(login_?)?(token|csrf|csrf_?token|xsrf|session|session_?id|sid|cookie|"
                         r"set-cookie|authorization|human_token|x-human-token)$", re.I)


def _secret_values_in(obj, path="$") -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if SECRET_KEYS.match(str(k)) and isinstance(v, str) and v.strip():
                out.append(f"{path}.{k}")
            out += _secret_values_in(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _secret_values_in(v, f"{path}[{i}]")
    return out


def test_replay_fixture_scanner():
    assert _secret_values_in({"a": {"csrf": "x"}}) == ["$.a.csrf"]
    assert _secret_values_in({"csrf": None, "authenticated": False, "cookie": ""}) == []
    assert _secret_values_in([{"Set-Cookie": "cp_human_session=abc"}])


def test_replay_fixtures_carry_no_token_csrf_or_session():
    files = sorted(p for p in REPLAY.rglob("*") if p.is_file()) if REPLAY.exists() else []
    if not files:
        pytest.skip("web/public/replay has no recorded fixtures yet (python -m cpath.api record not run)")
    local_token = None
    tok_file = ROOT / "var" / "human_token"
    if tok_file.exists():
        local_token = tok_file.read_text(encoding="utf-8").strip() or None
    bad = {}
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(ROOT).as_posix()
        problems = []
        if local_token and local_token in text:
            problems.append("contains var/human_token")
        if re.search(r"cp_human_session\s*=", text) or re.search(r"set-cookie", text, re.I):
            problems.append("contains a session cookie")
        if p.suffix == ".json":
            try:
                problems += _secret_values_in(json.loads(text))
            except ValueError:
                problems.append("not valid JSON")
        if problems:
            bad[rel] = problems
    assert not bad, f"replay fixtures leak secrets: {bad}"


# --------------------------------------------------------------------------- 4. MCP has no session/token tool


def test_mcp_exposes_no_session_login_or_token_tool():
    from cpath import mcp_server
    from cpath.runtime import mcp_tools

    tools = asyncio.run(mcp_server.build_server().list_tools())
    for t in tools:
        assert not re.search(r"session|login|logout|token|csrf|cookie|approve(?!d)", t.name.replace("request_approval", ""),
                             re.I), f"MCP tool {t.name!r} looks like a session/approval tool"
        props = set((t.input_schema or {}).get("properties", {}))
        assert not {p for p in props if re.search(r"session|csrf|cookie|login|token", p, re.I)}, (t.name, props)
    # the web session machinery is unreachable from the MCP modules
    for mod in (mcp_server, mcp_tools):
        src = inspect.getsource(mod)
        for forbidden in ("cpath.runtime.session", "HumanSessions", "new_login_token", "cp_human_session",
                          "X-CSRF", "csrf"):
            assert forbidden not in src, f"{mod.__name__} references {forbidden}"
