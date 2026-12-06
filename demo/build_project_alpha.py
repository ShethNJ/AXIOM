"""Deterministic builder for the synthetic demo project "Project Alpha" (see DEMO_SPEC.md).

Run:  python demo/build_project_alpha.py
Writes demo/project_alpha/project.json (a cpath.schemas.ProjectState) and demo/project_alpha/docs/<doc_id>.txt.

SYNTHETIC DATA. Every company, person, e-mail address and number below is fictional and was designed for the demo.
Every number the engine uses is backed by a Fact whose quote is an exact substring of a document; the span is
computed here with str.find and the quote must occur exactly once in its document (the build fails otherwise).
No randomness, no clock: the same code always writes the same bytes.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cpath.schemas import (  # noqa: E402
    Activity,
    Document,
    Duration,
    Fact,
    Lever,
    Milestone,
    Precedence,
    ProjectState,
    Reading,
    SourceRef,
    Submittal,
)

OUT_DIR = ROOT / "demo" / "project_alpha"
DAY0 = dt.date(2026, 12, 7)
BANNER = "SYNTHETIC DEMO DATA. All companies, people and e-mail addresses are fictional."


def day_of(date: dt.date) -> int:
    return (date - DAY0).days


def date_of(day: int) -> dt.date:
    return DAY0 + dt.timedelta(days=day)


def human(day: int) -> str:
    d = date_of(day)
    return f"{d.day} {d.strftime('%B %Y')}"


# --------------------------------------------------------------------------- documents

DOCS: list[Document] = []


def doc(doc_id: str, kind: str, sender: str, sent_day: int, subject: str, body: str) -> None:
    text = f"{BANNER}\n\n{body.strip()}\n"
    DOCS.append(Document(doc_id=doc_id, kind=kind, sender=sender, sent_day=sent_day, subject=subject, text=text))


doc(
    "D-OWNER-01", "email",
    "Sarah Whitlock <s.whitlock@halcyon-dc.example> (Owner's Project Manager, Halcyon Digital Infrastructure)",
    -21, "Project Alpha - Hall 2 energization date",
    f"""
From: Sarah Whitlock, Owner's Project Manager, Halcyon Digital Infrastructure
To: Jordan Hale, Project Manager, Oakridge Build Group (general contractor)
Date: {human(-21)}
Subject: Project Alpha - Hall 2 energization date

Jordan,

To confirm what we agreed at Tuesday's progress meeting: Hall 2 must be energized and commissioned no later than 12 March 2027.
Our first tenant starts IT load-in the week after, and that date is fixed in their lease.

Halls 1 and 3 are not affected by this note. Please flag any risk to the Hall 2 date as soon as you see it.

Regards,
Sarah
""",
)

doc(
    "D-EOR-01", "email",
    "Dana Okafor, PE <d.okafor@fennwick-eng.example> (Engineer of Record, Fennwick Engineering)",
    -2, "Project Alpha - review turnaround for open Hall 2 submittals",
    f"""
From: Dana Okafor, PE, Engineer of Record, Fennwick Engineering
To: Jordan Hale, Oakridge Build Group
Date: {human(-2)}
Subject: Project Alpha - review turnaround for open Hall 2 submittals

Jordan,

Our review turnaround for the open Hall 2 submittals, counted in calendar days from receipt of a complete package:

- 480 V switchgear shop drawings (Northbridge): 10 calendar days
- Breaker coordination study (Northbridge): 7 calendar days
- 2.5 MVA pad-mount transformer (Kestrel): 7 calendar days
- Standby generator (Tarn): 7 calendar days
- Busway, cable tray, lighting fixtures, fire alarm and BMS points list: 5 calendar days each

Our reviewers are booked on another job until the weekend, so no review can start before Monday 7 December 2026.

If it helps the Hall 2 date, we can expedite two of these reviews for an additional fee:
- Shop drawings: expedited review in 6 calendar days instead of 10, fee $2,500.
- Coordination study: expedited review in 4 calendar days instead of 7, fee $1,500.

As before, Northbridge cannot release the switchgear for fabrication until both the shop drawings and the coordination study are approved.

Dana
""",
)

doc(
    "D-SWGR-01", "email",
    "Ingrid Solberg <i.solberg@northbridge-switchgear.example> (Project Manager, Northbridge Switchgear)",
    -1, "Project Alpha 480 V switchgear - schedule and expedite options",
    f"""
From: Ingrid Solberg, Project Manager, Northbridge Switchgear
To: Jordan Hale, Oakridge Build Group
Date: {human(-1)}
Subject: Project Alpha 480 V switchgear - schedule and expedite options

Jordan,

Following your call, here is our schedule for the Hall 2 480 V switchgear lineup.

1. Fabrication takes 8 weeks (56 calendar days) and starts only after we hold both the approved shop drawings and the approved breaker coordination study.
2. Factory acceptance test (FAT): 5 calendar days, immediately after fabrication.
3. Road freight to site: 14 calendar days after a successful FAT.

Expedite options, priced today:
a) Factory overtime: 5 days off fabrication for $18,000.
b) Air freight instead of road: saves 9 days in transit for $26,000. Air capacity is tight this winter, so booking must be confirmed by 17 December 2026 or we release the slot.

We are finalising the revised shop drawings and the coordination study now.

Best regards,
Ingrid
""",
)

doc(
    "D-XFMR-01", "email",
    "Tom Achebe <t.achebe@kestrel-transformers.example> (Order Manager, Kestrel Transformers)",
    -3, "Project Alpha - 2.5 MVA pad-mount transformer delivery",
    f"""
From: Tom Achebe, Order Manager, Kestrel Transformers
To: Jordan Hale, Oakridge Build Group
Date: {human(-3)}
Subject: Project Alpha - 2.5 MVA pad-mount transformer delivery

Hello Jordan,

The 2.5 MVA pad-mount transformer for Hall 2 will be built in 60 calendar days from the date we receive the approved submittal.
Transit to site takes 12 calendar days after the unit leaves the factory.

Our winding shop is fully loaded, so we cannot offer any expedite on this unit.

Regards,
Tom
""",
)

doc(
    "D-UPS-01", "email",
    "Mei Lin Zhou <m.zhou@halden-power.example> (Account Manager, Halden Power Systems)",
    -1, "Project Alpha - UPS manufacturing slot and freight options",
    f"""
From: Mei Lin Zhou, Account Manager, Halden Power Systems
To: Jordan Hale, Oakridge Build Group
Date: {human(-1)}
Subject: Project Alpha - UPS manufacturing slot and freight options

Hi Jordan,

Good news: your UPS submittal is approved and manufacturing of the Hall 2 UPS modules begins on 7 December 2026.
Manufacturing takes 30 calendar days. After manufacturing, standard sea and road freight to site takes 20 calendar days.

If you want the UPS on site sooner, we can air-freight it for $40,000, which saves 12 days in transit.
To hold the air-freight slot, booking must be confirmed by 17 December 2026.

Kind regards,
Mei Lin
""",
)

doc(
    "D-ELEC-01", "email",
    "Luis Ortega <l.ortega@marlow-electrical.example> (Project Manager, Marlow Electrical, electrical subcontractor)",
    -2, "Project Alpha Hall 2 - installation durations and energization",
    f"""
From: Luis Ortega, Project Manager, Marlow Electrical (electrical subcontractor)
To: Jordan Hale, Oakridge Build Group
Date: {human(-2)}
Subject: Project Alpha Hall 2 - installation durations and energization

Jordan,

Our durations for the Hall 2 electrical installation, in calendar days. Each installation starts when its equipment is delivered to site.

- Install and terminate the 480 V switchgear: 10 calendar days
- Set and terminate the 2.5 MVA transformer: 6 calendar days
- Install the UPS: 8 calendar days

If the switchgear arrives late, we can put a second switchgear install crew on it: that takes 3 days off the switchgear installation for $9,000.

Hall 2 energization and commissioning takes 7 calendar days.
It can start only when the switchgear, transformer, UPS, busway, cable tray, lighting, fire alarm, BMS integration and standby generator are all complete.

Luis
""",
)

doc(
    "D-SCHED-01", "schedule",
    "Oakridge Build Group project controls",
    -7, "Project Alpha - Hall 2 baseline schedule extract (rev 3)",
    f"""
PROJECT ALPHA - HALL 2 BASELINE SCHEDULE EXTRACT (rev 3, data date {human(-7)})
Prepared by Oakridge Build Group project controls.
Durations in calendar days. All links are finish-to-start with zero lag.
Switchgear, transformer, UPS and energization durations come from the vendor and subcontractor letters and are not repeated here.

Activity id  | Activity                 | Duration | Predecessor
BUSWAY-FAB   | Busway fabrication       | 25       | SUB-BUSWAY-REV
BUSWAY-INST  | Install busway           | 6        | BUSWAY-FAB
TRAY-INST    | Install cable tray       | 15       | SUB-TRAY-REV
LIGHT-INST   | Install lighting         | 10       | SUB-LIGHT-REV
FA-INST      | Install fire alarm       | 12       | SUB-FA-REV
BMS-INT      | BMS integration          | 10       | SUB-BMS-REV
GEN-FAB      | Generator manufacturing  | 40       | SUB-GEN-REV
GEN-INST     | Set generator            | 5        | GEN-FAB
""",
)

# Submittal log rows: (id, title, vendor, contact, due_day, status, gates_activity, package)
SUBMITTALS = [
    ("SUB-SWGR-SD", "480 V switchgear shop drawings", "Northbridge Switchgear", "submittals@northbridge-switchgear.example", -12, "open", "SUB-SWGR-SD-REV", "480V switchgear"),
    ("SUB-SWGR-CS", "Breaker coordination study", "Northbridge Switchgear", "submittals@northbridge-switchgear.example", -9, "open", "SUB-SWGR-CS-REV", "480V switchgear"),
    ("SUB-XFMR", "2.5 MVA pad-mount transformer", "Kestrel Transformers", "orders@kestrel-transformers.example", -10, "open", "SUB-XFMR-REV", "transformer"),
    ("SUB-UPS", "UPS product data", "Halden Power Systems", "projects@halden-power.example", -30, "approved", "UPS-FAB", "ups"),
    ("SUB-BUSWAY", "Busway", "Corvane Busway", "submittals@corvane-busway.example", -15, "open", "SUB-BUSWAY-REV", "busway"),
    ("SUB-TRAY", "Cable tray", "Linfield Tray", "docs@linfield-tray.example", -8, "open", "SUB-TRAY-REV", "cable tray"),
    ("SUB-LIGHT", "Lighting fixtures", "Brightmoor Lighting", "submittals@brightmoor-lighting.example", -11, "open", "SUB-LIGHT-REV", "lighting"),
    ("SUB-FA", "Fire alarm", "Sentra Life Safety", "projects@sentra-safety.example", -20, "open", "SUB-FA-REV", "fire alarm"),
    ("SUB-BMS", "BMS points list", "Axiom Controls", "submittals@axiom-controls.example", -4, "open", "SUB-BMS-REV", "bms"),
    ("SUB-GEN", "Standby generator", "Tarn Generators", "orders@tarn-generators.example", -3, "open", "SUB-GEN-REV", "generator"),
]
STATUS_TEXT = {"open": "Open - not received", "approved": "Approved"}


def sublog_row(s: tuple) -> str:
    sid, title, vendor, contact, due, status, gates, _pkg = s
    return f"{sid:<12}| {title:<31}| {vendor:<23}| {contact:<42}| {date_of(due).isoformat()} | {STATUS_TEXT[status]:<20}| {gates}"


_rows = "\n".join(sublog_row(s) for s in SUBMITTALS)
doc(
    "D-SUBLOG-01", "submittal_log",
    "Oakridge Build Group document control",
    0, "Project Alpha - Hall 2 submittal log",
    f"""
PROJECT ALPHA - SUBMITTAL LOG, HALL 2 ELECTRICAL AND SYSTEMS (as of {human(0)})
Maintained by Oakridge Build Group document control. "Due" is the date the vendor's submittal was due to the engineer of record.
"Gates" is the schedule activity that cannot start until the submittal is received (or, for approved items, released).

ID          | Title                          | Vendor                 | Contact                                   | Due        | Status              | Gates
{_rows}
""",
)

doc(
    "D-BUSWAY-02", "email",
    "Rick Dawson <r.dawson@corvane-busway.example> (Inside Sales, Corvane Busway, Ohio, USA)",
    -1, "RE: Project Alpha busway - attic stock",
    f"""
From: Rick Dawson, Inside Sales, Corvane Busway (Ohio, USA)
To: Jordan Hale, Oakridge Build Group
Date: {human(-1)}
Subject: RE: Project Alpha busway - attic stock

Jordan,

Quick update on the owner's attic stock (spare plug-in units and tap boxes for the Hall 3 fit-out): the attic stock will ship 03/04.
This is separate from the Hall 2 busway run, which is still waiting on your submittal.

Thanks,
Rick
""",
)

DOC_BY_ID = {d.doc_id: d for d in DOCS}

# --------------------------------------------------------------------------- facts

FACTS: list[Fact] = []


def fact(fid: str, doc_id: str, quote: str, value, role: str, authority: str,
         confidence: float = 1.0, alternatives: list[Reading] | None = None) -> str:
    text = DOC_BY_ID[doc_id].text
    n = text.count(quote)
    if n != 1:
        raise ValueError(f"fact {fid}: quote must occur exactly once in {doc_id}, found {n}: {quote!r}")
    start = text.find(quote)
    end = start + len(quote)
    if text[start:end] != quote:  # pragma: no cover - paranoia
        raise ValueError(f"fact {fid}: span mismatch")
    if any(f.id == fid for f in FACTS):
        raise ValueError(f"duplicate fact id {fid}")
    FACTS.append(Fact(id=fid, value=value, source=SourceRef(doc_id=doc_id, start=start, end=end, quote=quote),
                      role=role, authority=authority, confidence=confidence, alternatives=alternatives or []))
    return fid


OWNER, EOR, VENDOR, SUB, GC = "owner", "engineer of record", "vendor", "subcontractor", "general contractor"

# owner
F_REQ = fact("F-OWNER-REQ-H2", "D-OWNER-01", "Hall 2 must be energized and commissioned no later than 12 March 2027",
             {"milestone": "ENERGIZE-H2", "required_day": 95, "date": "2027-03-12"}, "required", OWNER)

# engineer of record
F_EOR_REL = fact("F-EOR-RELEASE", "D-EOR-01", "no review can start before Monday 7 December 2026",
                 {"release_day": 0, "date": "2026-12-07"}, "committed", EOR)
F_EOR_SD = fact("F-EOR-SD-DUR", "D-EOR-01", "480 V switchgear shop drawings (Northbridge): 10 calendar days",
                {"activity": "SUB-SWGR-SD-REV", "duration_days": 10}, "committed", EOR)
F_EOR_CS = fact("F-EOR-CS-DUR", "D-EOR-01", "Breaker coordination study (Northbridge): 7 calendar days",
                {"activity": "SUB-SWGR-CS-REV", "duration_days": 7}, "committed", EOR)
F_EOR_XFMR = fact("F-EOR-XFMR-DUR", "D-EOR-01", "2.5 MVA pad-mount transformer (Kestrel): 7 calendar days",
                  {"activity": "SUB-XFMR-REV", "duration_days": 7}, "committed", EOR)
F_EOR_GEN = fact("F-EOR-GEN-DUR", "D-EOR-01", "Standby generator (Tarn): 7 calendar days",
                 {"activity": "SUB-GEN-REV", "duration_days": 7}, "committed", EOR)
F_EOR_5 = fact("F-EOR-5DAY-DUR", "D-EOR-01",
               "Busway, cable tray, lighting fixtures, fire alarm and BMS points list: 5 calendar days each",
               {"activities": ["SUB-BUSWAY-REV", "SUB-TRAY-REV", "SUB-LIGHT-REV", "SUB-FA-REV", "SUB-BMS-REV"],
                "duration_days": 5}, "committed", EOR)
F_L_SD = fact("F-L-SD-FAST", "D-EOR-01", "Shop drawings: expedited review in 6 calendar days instead of 10, fee $2,500.",
              {"lever": "L-SD-FAST", "target": "SUB-SWGR-SD-REV", "effect_days": 4, "cost_usd": 2500}, "committed", EOR)
F_L_CS = fact("F-L-CS-FAST", "D-EOR-01", "Coordination study: expedited review in 4 calendar days instead of 7, fee $1,500.",
              {"lever": "L-CS-FAST", "target": "SUB-SWGR-CS-REV", "effect_days": 3, "cost_usd": 1500}, "committed", EOR)

# switchgear vendor
F_SW_FAB = fact("F-SWGR-FAB-DUR", "D-SWGR-01", "Fabrication takes 8 weeks (56 calendar days)",
                {"activity": "SWGR-FAB", "duration_days": 56}, "committed", VENDOR)
F_SW_FAB_PRED = fact("F-SWGR-FAB-PRED", "D-SWGR-01",
                     "starts only after we hold both the approved shop drawings and the approved breaker coordination study",
                     {"activity": "SWGR-FAB", "predecessors": ["SUB-SWGR-SD-REV", "SUB-SWGR-CS-REV"]}, "committed", VENDOR)
F_SW_FAT = fact("F-SWGR-FAT", "D-SWGR-01", "Factory acceptance test (FAT): 5 calendar days, immediately after fabrication",
                {"activity": "SWGR-FAT", "duration_days": 5, "predecessors": ["SWGR-FAB"]}, "committed", VENDOR)
F_SW_SHIP = fact("F-SWGR-SHIP", "D-SWGR-01", "Road freight to site: 14 calendar days after a successful FAT",
                 {"activity": "SWGR-SHIP", "duration_days": 14, "predecessors": ["SWGR-FAT"]}, "committed", VENDOR)
F_L_OT = fact("F-L-SWGR-OT", "D-SWGR-01", "Factory overtime: 5 days off fabrication for $18,000",
              {"lever": "L-SWGR-OT", "target": "SWGR-FAB", "effect_days": 5, "cost_usd": 18000}, "committed", VENDOR)
F_L_SWAIR = fact("F-L-SWGR-AIR", "D-SWGR-01", "Air freight instead of road: saves 9 days in transit for $26,000",
                 {"lever": "L-SWGR-AIR", "target": "SWGR-SHIP", "effect_days": 9, "cost_usd": 26000}, "committed", VENDOR)
F_L_SWAIR_DL = fact("F-L-SWGR-AIR-DEADLINE", "D-SWGR-01", "booking must be confirmed by 17 December 2026",
                    {"lever": "L-SWGR-AIR", "valid_until_day": 10, "date": "2026-12-17"}, "committed", VENDOR)

# transformer vendor
F_XF_FAB = fact("F-XFMR-FAB", "D-XFMR-01", "will be built in 60 calendar days from the date we receive the approved submittal",
                {"activity": "XFMR-FAB", "duration_days": 60, "predecessors": ["SUB-XFMR-REV"]}, "committed", VENDOR)
F_XF_SHIP = fact("F-XFMR-SHIP", "D-XFMR-01", "Transit to site takes 12 calendar days after the unit leaves the factory",
                 {"activity": "XFMR-SHIP", "duration_days": 12, "predecessors": ["XFMR-FAB"]}, "committed", VENDOR)

# UPS vendor
F_UPS_REL = fact("F-UPS-RELEASE", "D-UPS-01", "manufacturing of the Hall 2 UPS modules begins on 7 December 2026",
                 {"activity": "UPS-FAB", "release_day": 0, "date": "2026-12-07"}, "committed", VENDOR)
F_UPS_FAB = fact("F-UPS-FAB-DUR", "D-UPS-01", "Manufacturing takes 30 calendar days.",
                 {"activity": "UPS-FAB", "duration_days": 30}, "committed", VENDOR)
F_UPS_SHIP = fact("F-UPS-SHIP", "D-UPS-01", "After manufacturing, standard sea and road freight to site takes 20 calendar days",
                  {"activity": "UPS-SHIP", "duration_days": 20, "predecessors": ["UPS-FAB"]}, "committed", VENDOR)
F_L_UPSAIR = fact("F-L-UPS-AIR", "D-UPS-01", "we can air-freight it for $40,000, which saves 12 days in transit",
                  {"lever": "L-UPS-AIR", "target": "UPS-SHIP", "effect_days": 12, "cost_usd": 40000}, "committed", VENDOR)
F_L_UPSAIR_DL = fact("F-L-UPS-AIR-DEADLINE", "D-UPS-01", "booking must be confirmed by 17 December 2026",
                     {"lever": "L-UPS-AIR", "valid_until_day": 10, "date": "2026-12-17"}, "committed", VENDOR)

# electrical subcontractor
F_EL_DELIV = fact("F-ELEC-INSTALL-PRED", "D-ELEC-01", "Each installation starts when its equipment is delivered to site.",
                  {"after_delivery": {"SWGR-INST": "SWGR-SHIP", "XFMR-INST": "XFMR-SHIP", "UPS-INST": "UPS-SHIP"}},
                  "committed", SUB)
F_EL_SW = fact("F-ELEC-SWGR-INST", "D-ELEC-01", "Install and terminate the 480 V switchgear: 10 calendar days",
               {"activity": "SWGR-INST", "duration_days": 10}, "committed", SUB)
F_EL_XF = fact("F-ELEC-XFMR-INST", "D-ELEC-01", "Set and terminate the 2.5 MVA transformer: 6 calendar days",
               {"activity": "XFMR-INST", "duration_days": 6}, "committed", SUB)
F_EL_UPS = fact("F-ELEC-UPS-INST", "D-ELEC-01", "Install the UPS: 8 calendar days",
                {"activity": "UPS-INST", "duration_days": 8}, "committed", SUB)
F_L_CREW = fact("F-L-SWGR-CREW", "D-ELEC-01",
                "second switchgear install crew on it: that takes 3 days off the switchgear installation for $9,000",
                {"lever": "L-SWGR-CREW", "target": "SWGR-INST", "effect_days": 3, "cost_usd": 9000}, "committed", SUB)
F_EL_EN = fact("F-ELEC-ENERGIZE-DUR", "D-ELEC-01", "Hall 2 energization and commissioning takes 7 calendar days.",
               {"activity": "ENERGIZE-H2", "duration_days": 7}, "committed", SUB)
ENERGIZE_PREDS = ["SWGR-INST", "XFMR-INST", "UPS-INST", "BUSWAY-INST", "TRAY-INST", "LIGHT-INST", "FA-INST",
                  "BMS-INT", "GEN-INST"]
F_EL_EN_PRED = fact("F-ELEC-ENERGIZE-PRED", "D-ELEC-01",
                    "It can start only when the switchgear, transformer, UPS, busway, cable tray, lighting, fire alarm, "
                    "BMS integration and standby generator are all complete.",
                    {"activity": "ENERGIZE-H2", "predecessors": ENERGIZE_PREDS}, "committed", SUB)

# baseline schedule (general contractor's forecast durations)
SCHED_ROWS = [  # (activity, duration, predecessor)
    ("BUSWAY-FAB", 25, "SUB-BUSWAY-REV"),
    ("BUSWAY-INST", 6, "BUSWAY-FAB"),
    ("TRAY-INST", 15, "SUB-TRAY-REV"),
    ("LIGHT-INST", 10, "SUB-LIGHT-REV"),
    ("FA-INST", 12, "SUB-FA-REV"),
    ("BMS-INT", 10, "SUB-BMS-REV"),
    ("GEN-FAB", 40, "SUB-GEN-REV"),
    ("GEN-INST", 5, "GEN-FAB"),
]
_sched_lines = {line.split("|")[0].strip(): line for line in DOC_BY_ID["D-SCHED-01"].text.splitlines() if "|" in line}
F_SCHED: dict[str, str] = {}
for act, dur, pred in SCHED_ROWS:
    line = _sched_lines[act]
    cells = [c.strip() for c in line.split("|")]
    if int(cells[2]) != dur or cells[3] != pred:
        raise ValueError(f"schedule row for {act} does not say {dur} days after {pred}: {line!r}")
    F_SCHED[act] = fact(f"F-SCHED-{act}", "D-SCHED-01", line.rstrip(),
                        {"activity": act, "duration_days": dur, "predecessors": [pred]}, "forecast", GC)

# submittal log rows
F_SUBLOG: dict[str, str] = {}
for s in SUBMITTALS:
    sid, _title, _vendor, contact, due, status, gates, _pkg = s
    F_SUBLOG[sid] = fact(f"F-LOG-{sid}", "D-SUBLOG-01", sublog_row(s).rstrip(),
                         {"submittal": sid, "due_day": due, "due_date": date_of(due).isoformat(), "status": status,
                          "gates_activity": gates, "vendor_email": contact}, "actual", GC)

# Phase B (V4) ambiguity: US vendor writes "03/04". Deliberately NOT linked to any activity, precedence, milestone,
# lever or submittal: it must not change any network number in Phase A.
F_BUSWAY_AMBIG = fact(
    "F-BUSWAY-ATTIC-SHIP", "D-BUSWAY-02", "the attic stock will ship 03/04",
    "2027-03-04", "forecast", VENDOR, confidence=0.8,
    alternatives=[
        Reading(value="2027-03-04", probability=0.8, note="US month/day reading: 4 March 2027 (vendor is in Ohio, USA)"),
        Reading(value="2027-04-03", probability=0.2, note="day/month reading: 3 April 2027"),
    ],
)

# --------------------------------------------------------------------------- network

SPEC_ACTIVITIES = [  # (id, name, package, duration, release_day, fact_ids)
    ("SUB-SWGR-SD-REV", "Engineer review: 480 V switchgear shop drawings", "480V switchgear", 10, 0, [F_EOR_SD, F_EOR_REL]),
    ("SUB-SWGR-CS-REV", "Engineer review: breaker coordination study", "480V switchgear", 7, 0, [F_EOR_CS, F_EOR_REL]),
    ("SWGR-FAB", "480 V switchgear fabrication", "480V switchgear", 56, None, [F_SW_FAB]),
    ("SWGR-FAT", "Switchgear factory acceptance test", "480V switchgear", 5, None, [F_SW_FAT]),
    ("SWGR-SHIP", "Ship switchgear to site", "480V switchgear", 14, None, [F_SW_SHIP]),
    ("SWGR-INST", "Install and terminate switchgear", "480V switchgear", 10, None, [F_EL_SW]),
    ("SUB-XFMR-REV", "Engineer review: 2.5 MVA pad-mount transformer submittal", "transformer", 7, 0, [F_EOR_XFMR, F_EOR_REL]),
    ("XFMR-FAB", "Transformer fabrication", "transformer", 60, None, [F_XF_FAB]),
    ("XFMR-SHIP", "Ship transformer to site", "transformer", 12, None, [F_XF_SHIP]),
    ("XFMR-INST", "Set and terminate transformer", "transformer", 6, None, [F_EL_XF]),
    ("UPS-FAB", "UPS manufacturing (submittal already approved)", "ups", 30, 0, [F_UPS_FAB, F_UPS_REL, F_SUBLOG["SUB-UPS"]]),
    ("UPS-SHIP", "Ship UPS to site", "ups", 20, None, [F_UPS_SHIP]),
    ("UPS-INST", "Install UPS", "ups", 8, None, [F_EL_UPS]),
    ("SUB-BUSWAY-REV", "Engineer review: busway", "busway", 5, 0, [F_EOR_5, F_EOR_REL]),
    ("BUSWAY-FAB", "Busway fabrication", "busway", 25, None, [F_SCHED["BUSWAY-FAB"]]),
    ("BUSWAY-INST", "Install busway", "busway", 6, None, [F_SCHED["BUSWAY-INST"]]),
    ("SUB-TRAY-REV", "Engineer review: cable tray", "cable tray", 5, 0, [F_EOR_5, F_EOR_REL]),
    ("TRAY-INST", "Install cable tray", "cable tray", 15, None, [F_SCHED["TRAY-INST"]]),
    ("SUB-LIGHT-REV", "Engineer review: lighting fixtures", "lighting", 5, 0, [F_EOR_5, F_EOR_REL]),
    ("LIGHT-INST", "Install lighting", "lighting", 10, None, [F_SCHED["LIGHT-INST"]]),
    ("SUB-FA-REV", "Engineer review: fire alarm", "fire alarm", 5, 0, [F_EOR_5, F_EOR_REL]),
    ("FA-INST", "Install fire alarm", "fire alarm", 12, None, [F_SCHED["FA-INST"]]),
    ("SUB-BMS-REV", "Engineer review: BMS points list", "bms", 5, 0, [F_EOR_5, F_EOR_REL]),
    ("BMS-INT", "BMS integration", "bms", 10, None, [F_SCHED["BMS-INT"]]),
    ("SUB-GEN-REV", "Engineer review: standby generator", "generator", 7, 0, [F_EOR_GEN, F_EOR_REL]),
    ("GEN-FAB", "Generator manufacturing", "generator", 40, None, [F_SCHED["GEN-FAB"]]),
    ("GEN-INST", "Set generator", "generator", 5, None, [F_SCHED["GEN-INST"]]),
    ("ENERGIZE-H2", "Hall 2 energization and commissioning", "energization", 7, None, [F_EL_EN]),
]

SPEC_PRECEDENCES = [  # (before, after, fact_ids)
    ("SUB-SWGR-SD-REV", "SWGR-FAB", [F_SW_FAB_PRED]),
    ("SUB-SWGR-CS-REV", "SWGR-FAB", [F_SW_FAB_PRED]),
    ("SWGR-FAB", "SWGR-FAT", [F_SW_FAT]),
    ("SWGR-FAT", "SWGR-SHIP", [F_SW_SHIP]),
    ("SWGR-SHIP", "SWGR-INST", [F_EL_DELIV]),
    ("SUB-XFMR-REV", "XFMR-FAB", [F_XF_FAB]),
    ("XFMR-FAB", "XFMR-SHIP", [F_XF_SHIP]),
    ("XFMR-SHIP", "XFMR-INST", [F_EL_DELIV]),
    ("UPS-FAB", "UPS-SHIP", [F_UPS_SHIP]),
    ("UPS-SHIP", "UPS-INST", [F_EL_DELIV]),
] + [(pred, act, [F_SCHED[act]]) for act, _dur, pred in SCHED_ROWS] + [
    (p, "ENERGIZE-H2", [F_EL_EN_PRED]) for p in ENERGIZE_PREDS
]

SPEC_LEVERS = [  # (id, name, target, effect, cost, valid_until_day, owner_role, fact_ids)
    ("L-UPS-AIR", "Air-freight the UPS", "UPS-SHIP", 12, 40000, 10, "UPS vendor (Halden Power Systems)", [F_L_UPSAIR, F_L_UPSAIR_DL]),
    ("L-SWGR-OT", "Switchgear factory overtime", "SWGR-FAB", 5, 18000, None, "switchgear vendor (Northbridge Switchgear)", [F_L_OT]),
    ("L-SWGR-AIR", "Air-freight the switchgear", "SWGR-SHIP", 9, 26000, 10, "switchgear vendor (Northbridge Switchgear)", [F_L_SWAIR, F_L_SWAIR_DL]),
    ("L-SWGR-CREW", "Second switchgear install crew", "SWGR-INST", 3, 9000, None, "electrical subcontractor (Marlow Electrical)", [F_L_CREW]),
    ("L-SD-FAST", "Expedited engineer review: shop drawings", "SUB-SWGR-SD-REV", 4, 2500, None, "engineer of record (Fennwick Engineering)", [F_L_SD]),
    ("L-CS-FAST", "Expedited engineer review: coordination study", "SUB-SWGR-CS-REV", 3, 1500, None, "engineer of record (Fennwick Engineering)", [F_L_CS]),
]


def build() -> ProjectState:
    activities = [
        Activity(id=a, name=n, package=pkg, duration=Duration(nominal_days=d), release_day=r, fact_ids=fids)
        for a, n, pkg, d, r, fids in SPEC_ACTIVITIES
    ]
    precedences = [Precedence(before=b, after=a, lag_days=0, fact_ids=fids) for b, a, fids in SPEC_PRECEDENCES]
    milestones = [Milestone(id="ENERGIZE-H2", name="Hall 2 energization", activity="ENERGIZE-H2",
                            required_day=day_of(dt.date(2027, 3, 12)), fact_ids=[F_REQ])]
    levers = [
        Lever(id=i, name=n, kind="shorten", target=t, effect_days=e, cost_usd=float(c), owner_role=o,
              valid_until_day=v, fact_ids=fids)
        for i, n, t, e, c, v, o, fids in SPEC_LEVERS
    ]
    submittals = [
        Submittal(id=sid, title=title, package=pkg, vendor=vendor, vendor_email=contact, due_day=due, status=status,
                  gates_activity=gates, fact_ids=[F_SUBLOG[sid]])
        for sid, title, vendor, contact, due, status, gates, pkg in SUBMITTALS
    ]
    state = ProjectState(
        project_id="project-alpha", name="Project Alpha (synthetic)", day0_date=DAY0.isoformat(), today=0,
        documents=DOCS, facts=FACTS, activities=activities, precedences=precedences, milestones=milestones,
        levers=levers, submittals=submittals,
    )
    _self_check(state)
    return state


def _self_check(state: ProjectState) -> None:
    ids = {a.id for a in state.activities}
    fact_ids = {f.id for f in state.facts}
    for f in state.facts:
        if state.doc(f.source.doc_id).text[f.source.start:f.source.end] != f.source.quote:
            raise ValueError(f"bad span for {f.id}")
    for p in state.precedences:
        if p.before not in ids or p.after not in ids:
            raise ValueError(f"precedence references unknown activity: {p}")
    for obj in [*state.activities, *state.precedences, *state.milestones, *state.levers, *state.submittals]:
        if not obj.fact_ids or not set(obj.fact_ids) <= fact_ids:
            raise ValueError(f"missing or unknown fact ids on {obj}")
    for lv in state.levers:
        if lv.target not in ids:
            raise ValueError(f"lever {lv.id} targets unknown activity {lv.target}")
    for s in state.submittals:
        if s.gates_activity not in ids:
            raise ValueError(f"submittal {s.id} gates unknown activity {s.gates_activity}")
    if date_of(10) != dt.date(2026, 12, 17) or date_of(95) != dt.date(2027, 3, 12):
        raise ValueError("day arithmetic is off")


def main() -> None:
    state = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "project.json").write_text(state.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    docs_dir = OUT_DIR / "docs"
    docs_dir.mkdir(exist_ok=True)
    for d in state.documents:
        header = f"doc_id: {d.doc_id}\nkind: {d.kind}\nsender: {d.sender}\nsent_day: {d.sent_day} ({date_of(d.sent_day).isoformat()})\nsubject: {d.subject}\n---\n"
        (docs_dir / f"{d.doc_id}.txt").write_text(header + d.text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT_DIR / 'project.json'}: {len(state.documents)} documents, {len(state.facts)} facts, "
          f"{len(state.activities)} activities, {len(state.precedences)} precedences, {len(state.levers)} levers, "
          f"{len(state.submittals)} submittals")


if __name__ == "__main__":
    main()
