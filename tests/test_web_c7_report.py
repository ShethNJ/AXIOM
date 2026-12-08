"""The C7 held-out aggregate shown in the web UI is a byte-for-byte copy of the committed frozen report."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_web_c7_report_is_the_committed_frozen_report():
    src = ROOT / "results/v6/c7-heldout-frozen-v1/report.json"
    web = ROOT / "web/public/v6/c7-heldout-frozen-v1.json"
    assert web.read_bytes() == src.read_bytes()
