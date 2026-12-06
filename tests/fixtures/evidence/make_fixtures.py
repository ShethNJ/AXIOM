"""Writes the evidence fixtures (one small e-mail set per phenomenon). Run: python tests/fixtures/evidence/make_fixtures.py

SYNTHETIC DATA. Every company, person, address and date below is invented for the tests; every address uses a
reserved .example domain. Day 0 = Monday 4 January 2027.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = "SYNTHETIC test fixture for cpath.evidence (invented companies and people, .example domains)"
DAY0 = "2027-01-04"

ALIASES = {"entities": [
    {"key": "CHLR", "aliases": ["chiller", "chillers"], "activities": {"fabrication": "CHLR-FAB", "ship": "CHLR-SHIP"}},
    {"key": "AHU", "aliases": ["AHU", "AHUs", "air handling units"], "activities": {"ship": "AHU-SHIP"}},
    {"key": "SWBD", "aliases": ["switchboard", "main switchboard"], "activities": {"ship": "SWBD-SHIP"}},
    {"key": "PUMP", "aliases": ["pumps", "pump skid"], "activities": {"ship": "PUMP-SHIP"}},
    {"key": "SPARE", "aliases": ["spare pumps"], "activities": {"ship": "SPARE-SHIP"}},
    {"key": "PANEL", "aliases": ["panels", "distribution panels"], "activities": {"ship": "PANEL-SHIP"}},
    {"key": "FAN", "aliases": ["cooling tower fans", "fans"], "activities": {"ship": "FAN-SHIP"}},
    {"key": "DRUM", "aliases": ["cable drums"], "activities": {"ship": "DRUM-SHIP"}},
    {"key": "GEN", "aliases": ["generators", "generator"], "activities": {"ship": "GEN-SHIP"}},
    {"key": "XFMR", "aliases": ["transformers", "transformer"], "activities": {"ship": "XFMR-SHIP"}},
    {"key": "SD", "aliases": ["shop drawings", "switchgear shop drawings"], "kind": "submittal",
     "activities": {"review": "SD-REV"}, "weight": 3},
]}
ROLES = {"arctic-chillers.example": "vendor", "breeze-ahu.example": "vendor", "volt-boards.example": "vendor",
         "acme-pumps.us.example": "vendor", "deccan-pumps.in.example": "vendor", "panelworks.example": "vendor",
         "stator-gen.example": "vendor", "fastlane-freight.example": "carrier", "coil-xfmr.example": "vendor",
         "harbor-gc.example": "general contractor", "pune-site.in.example": "general contractor",
         "ridge-eor.example": "engineer of record", "brightswitch.example": "vendor"}


def doc(doc_id, sender, sent_day, subject, body, kind="email", **kw):
    d = {"doc_id": doc_id, "kind": kind, "sender": sender, "sent_day": sent_day, "subject": subject,
         "text": f"{LABEL}\n\n{body.strip()}\n"}
    d.update(kw)
    return d


VENDOR_CH = "Lena Frost <l.frost@arctic-chillers.example> (Sales, Arctic Chillers)"
FIXTURES = {
    "out_of_order": [
        doc("OOO-1", VENDOR_CH, 2, "Chiller delivery",
            "Hi,\n\nCurrent estimate: the chillers arrive on site on 10 March 2027.\n\nLena"),
        doc("OOO-2", VENDOR_CH, 5, "RE: Chiller delivery",
            "Hi,\n\nUpdate: the chillers are now expected on site on 17 March 2027.\n\nLena"),
        doc("OOO-3", VENDOR_CH, 9, "RE: Chiller delivery",
            "Hi,\n\nGood news, we recovered some time. The chillers are now expected on site on 15 March 2027.\n\nLena"),
    ],
    "correction": [
        doc("COR-1", VENDOR_CH, 3, "Chiller shipping",
            "Hi,\n\nThe chillers will ship on 12 March 2027.\n\nLena"),
        doc("COR-2", VENDOR_CH, 3, "RE: Chiller shipping",
            "Hi,\n\nCorrection: the chillers will ship on 19 March 2027, not 12 March.\n\nLena"),
        doc("COR-3", "Omar Reyes <o.reyes@breeze-ahu.example> (Sales, Breeze AHU)", 2, "AHU delivery",
            "Hello,\n\nThe AHUs will be delivered on 8 March 2027.\n\nOmar"),
        doc("COR-4", "Omar Reyes <o.reyes@breeze-ahu.example> (Sales, Breeze AHU)", 4, "RE: AHU delivery",
            "Hello,\n\nPlease disregard my previous email about the AHU delivery date; I will send a confirmed date "
            "next week.\n\nOmar"),
        doc("COR-5", "Ana Lind <a.lind@volt-boards.example> (Sales, Volt Boards)", 2, "Switchboard",
            "Hi,\n\nThe main switchboard will be delivered on 9 March 2027.\n\nAna"),
    ],
    "quoted_thread": [
        doc("QT-1", "Site Team <site@harbor-gc.example> (general contractor site team)", 6,
            "RE: Switchboard delivery",
            "Ana,\n\nThanks. We now need the switchboard on site by 1 March 2027 at the latest.\n\n"
            "On 4 Jan 2027, Ana Lind <a.lind@volt-boards.example> wrote:\n"
            "> The main switchboard will ship 2 March 2027.\n"
            "> Delivery on site 5 March 2027.\n"),
        doc("QT-2", "Ana Lind <a.lind@volt-boards.example> (Sales, Volt Boards)", 7, "RE: Switchboard delivery",
            "Understood. The switchboard is expected on site on 3 March 2027.\n\n"
            "-----Original Message-----\n"
            "From: Site Team <site@harbor-gc.example>\nSent: 10 January 2027\n"
            "We now need the switchboard on site by 1 March 2027 at the latest.\n"
            "The old plan said delivery on site 5 March 2027.\n"),
    ],
    "ambiguous_locale": [
        doc("AMB-1", "Jim Carter <j.carter@acme-pumps.us.example> (Sales, Acme Pumps, Houston, Texas, USA)", 2,
            "Pump skid shipping",
            "To: Site Team <team@pune-site.in.example> (Pune, India)\n\nHi team,\n\n"
            "The pump skid will ship 03/04.\n\nJim"),
        doc("AMB-2", "Priya Nair <p.nair@deccan-pumps.in.example> (Sales, Deccan Pumps, Pune, India)", 2,
            "Spare pumps",
            "Hello,\n\nThe spare pumps will ship 05/06.\n\nPriya"),
    ],
    "ambiguous_locale_history": [
        doc("AMBH-1", "Jim Carter <j.carter@acme-pumps.us.example> (Sales, Acme Pumps)", 1, "Pump skid FAT",
            "Hi,\n\nFactory test of the pump skid passed on 12/21.\n\nJim"),
        doc("AMBH-2", "Jim Carter <j.carter@acme-pumps.us.example> (Sales, Acme Pumps)", 2, "Pump skid shipping",
            "To: Site Team <team@pune-site.in.example> (Pune, India)\n\nThe pump skid will ship 03/04.\n\nJim"),
        doc("AMBH-3", "Priya Nair <p.nair@deccan-pumps.in.example> (Sales, Deccan Pumps)", 1, "Spare pumps FAT",
            "Hello,\n\nThe spare pumps passed their test on 21/12.\n\nPriya"),
        doc("AMBH-4", "Priya Nair <p.nair@deccan-pumps.in.example> (Sales, Deccan Pumps)", 2, "Spare pumps",
            "Hello,\n\nThe spare pumps will ship 05/06.\n\nPriya"),
    ],
    "relative_date": [
        doc("REL-1", "Ben Ito <b.ito@panelworks.example> (Sales, Panelworks)", 2, "Distribution panels",
            "Hi,\n\nThe distribution panels will ship in two weeks.\n\nBen"),
        doc("REL-2", "Ben Ito <b.ito@panelworks.example> (Sales, Panelworks)", 2, "Cooling tower fans",
            "Hi,\n\nThe cooling tower fans ship next Friday.\n\nBen"),
        doc("REL-3", "Ben Ito <b.ito@panelworks.example> (Sales, Panelworks)", 2, "Cable drums",
            "Hi,\n\nThe cable drums will be delivered by end of month.\n\nBen"),
    ],
    "iso_week": [
        doc("WK-1", "Karl Stein <k.stein@stator-gen.example> (Sales, Stator Generators)", 3, "Generator delivery",
            "Hello,\n\nThe generators will be delivered to site in CW 12.\n\nKarl"),
        doc("WK-2", "Karl Stein <k.stein@stator-gen.example> (Sales, Stator Generators)", 3, "Transformer delivery",
            "Hello,\n\nTransformer shipment is planned for wk 32.\n\nKarl"),
    ],
    "stale_vs_commitment": [
        doc("STL-1", "Karl Stein <k.stein@stator-gen.example> (Sales, Stator Generators)", 1,
            "Purchase order acknowledgement PO-77812",
            "PO acknowledgement for PO-77812.\n\nWe confirm delivery of the generators on site on 1 March 2027.\n",
            kind="po"),
        doc("STL-2", "Karl Stein <k.stein@stator-gen.example> (Sales, Stator Generators)", 6, "Generator status",
            "Hello,\n\nOur current estimate for delivery of the generators on site is 12 March 2027.\n\nKarl"),
        doc("STL-3", "Lena Frost <l.frost@arctic-chillers.example> (Sales, Arctic Chillers)", 2, "Chiller estimate",
            "Hi,\n\nOur estimate: the chillers arrive on site on 20 February 2027.\n\nLena"),
        doc("STL-4", "Lena Frost <l.frost@arctic-chillers.example> (Sales, Arctic Chillers)", 6,
            "Order acknowledgement",
            "Order acknowledgement.\n\nWe confirm delivery of the chillers on site on 1 March 2027.\n", kind="po"),
        doc("STL-5", "Dispatch <dispatch@stator-gen.example> (Sales, Stator Generators)", 20,
            "Shipping notice: generators",
            "SHIPPING NOTICE\n\nThe generators were shipped on 22 January 2027 and were delivered on site on "
            "26 January 2027.\n", kind="shipping_notice"),
    ],
    "conflict": [
        doc("CON-1", "Karl Stein <k.stein@stator-gen.example> (Sales, Stator Generators)", 7, "Transformer ETA",
            "Hello,\n\nThe transformers are expected on site on 10 March 2027.\n\nKarl"),
        doc("CON-2", "Rita Gomez <r.gomez@fastlane-freight.example> (Dispatch, Fastlane Freight, carrier)", 7,
            "Transformer haul",
            "Hi,\n\nOur ETA for the transformers on site is 14 March 2027.\n\nRita"),
    ],
    "incoterm_shift": [
        doc("INC-1", "Tom Reed <t.reed@coil-xfmr.example> (Sales, Coil Transformers)", 1, "Transformer terms",
            "Hi,\n\nThe transformers will be delivered DDP site on 10 March 2027.\n\nTom"),
        doc("INC-2", "Tom Reed <t.reed@coil-xfmr.example> (Sales, Coil Transformers)", 5, "RE: Transformer terms",
            "Hi,\n\nPlease note the transformers will be ready EXW on 10 March 2027; transit to site takes 9 days."
            "\n\nTom"),
    ],
    "status_authority": [
        doc("STA-1", "Max Bell <m.bell@brightswitch.example> (Sales, Brightswitch)", 4, "Shop drawings",
            "Hi,\n\nGood news: the switchgear shop drawings are approved.\n\nMax"),
        doc("STA-2", "Dana Ruiz, PE <d.ruiz@ridge-eor.example> (Engineer of Record, Ridge Engineering)", 3,
            "Shop drawings review",
            "Team,\n\nThe switchgear shop drawings were returned Revise and Resubmit.\n\nDana"),
    ],
}


def main() -> None:
    for name, docs in FIXTURES.items():
        data = {"_label": LABEL, "day0": DAY0, "aliases": ALIASES, "sender_roles": ROLES, "documents": docs}
        (HERE / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(FIXTURES)} fixtures to {HERE}")


if __name__ == "__main__":
    main()
