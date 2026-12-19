"""One BPMN 2.0 workflow per division (Sales, Production, Procurement, Warehouse, Finance).

Run:  python docs/diagrams/division_workflows.py     (writes Division_<name>.svg)

Every division follows the same skeleton, on purpose: trigger -> deterministic rule ->
case with evidence -> the division's approver decides -> hand-off to another division.
Only the rule, the thresholds and the approver differ. That shared case life cycle is
what keeps five divisions manageable (BLUEPRINT 4.4). Same notation as bpmn_workflows.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bpmn_workflows import INK, NAVY, SYS, Svg

W, H = 1340, 850


@dataclass(frozen=True)
class Division:
    key: str
    name: str
    lanes: tuple[str, str]          # (trigger lane, approver lane); the middle lane is the system
    start: tuple[str, str]          # (label, kind: message / timer)
    first: str                      # task in the trigger lane
    check: str                      # rule evaluation (system)
    rule: str                       # gateway question
    branches: tuple[str, str]       # (no-case branch, case branch)
    no_case: str                    # end label when no case
    case: str                       # case creation (system)
    review: str                     # approver task
    approve: str
    approve_to: str                 # message receiver after approval
    reject: str
    reject_to: str
    notes: tuple[str, ...]


DIVISIONS = (
    Division(
        "Sales", "Sales: large dealer order",
        ("Sales staff\n(wu.sales)", "Production Planner"),
        ("Dealer order", "message"),
        "Enter and confirm\nsale order in Odoo",
        "Compare each line\nwith the bike's\nmonthly forecast",
        "Line > 25% of\nforecast?", ("no", "yes"),
        "Normal plan\ncovers it",
        "Open DEMAND_SPIKE:\nline load vs 360,\nshort parts (BOM)",
        "Review line load\nand short parts",
        "Approve: overtime,\nadjust work orders", "Procurement: re-check\nshort parts",
        "Reject: ask Sales\nto move the date", "Sales: new date\nfor the dealer",
        ("Rule: one order line is more than 25% of that bike's monthly forecast",
         "Severity: Critical if the line or a part cannot cope, otherwise Warning",
         "Approver: Production Planner; Sales staff cannot approve the impact of their own order",
         "Evidence in the case: order, forecast, line load (e.g. 452 / 360), short parts",
         "Case states: READY_FOR_REVIEW -> APPROVED / REJECTED -> RECORDED; all in audit_log")),
    Division(
        "Production", "Production: assembly line capacity",
        ("Scheduler\n(timer)", "Production Planner"),
        ("1st of month", "timer"),
        "Start the monthly\nplan run",
        "Forecast bikes,\nadd up assembly\nline load",
        "Load > 360\nbikes / month?", ("no", "yes"),
        "Plan released\nas drafts",
        "Open CAPACITY case:\nload, over-by,\noptions",
        "Choose overtime,\nbuild ahead\nor cut the plan",
        "Approve overtime:\nkeep work orders", "Procurement: parts\nfor the full plan",
        "Cut the plan:\nreduce work orders", "Sales: move dealer\ndelivery dates",
        ("Rule: bikes planned this month > 360 (one shared line, 18 bikes / day x 20 days)",
         "Also: on a supplier shortage the BOM is walked upwards to list work orders at risk",
         "Approver: Production Planner; the scheduler opens the case but never changes orders",
         "Evidence: forecast per bike, load, capacity, over-by (July 2026: 535 bikes = 149%)",
         "Case states: READY_FOR_REVIEW -> APPROVED / REJECTED -> RECORDED; all in audit_log")),
    Division(
        "Procurement", "Procurement: supplier delay",
        ("Buyer\n(lin.buyer)", "Procurement Manager"),
        ("Delay notice", "message"),
        "Update the PO\ndelivery date\nin Odoo",
        "Recompute cover\nwith the new\nlead time",
        "Available <\nd x L_new + SS?", ("no", "yes"),
        "Logged as\ncheck OK",
        "Open SUPPLIER_\nSHORTAGE: gap, WOs\nat risk, AI note",
        "Review evidence\n(Gemini note is\nadvice only)",
        "Approve: draft\nemergency RFQ", "Finance: budget gate\nWarehouse: room limit",
        "Reject: record\nthe reason", "Buyer: follow up\nwith the supplier",
        ("Rule: free stock + confirmed incoming inside the new lead time < d x L_new + SS",
         "Severity: Warning below ROP, Critical below lead-time demand (d x L)",
         "Approver: Procurement Manager; the approval is bound to the approved quantity",
         "The RFQ stays a draft until Finance (budget) and Warehouse (room) have agreed",
         "A repeated notice is ignored (processed_event); every step is in audit_log")),
    Division(
        "Warehouse", "Warehouse: short delivery",
        ("Warehouse staff\n(ho.warehouse)", "Warehouse Manager"),
        ("Delivery", "message"),
        "Count and validate\nthe receipt\nin Odoo",
        "Compare received\nwith the PO line",
        "Short by more\nthan 2%?", ("no", "yes"),
        "Stock\nupdated",
        "Open SHORT_RECEIPT;\nre-check cover\nwithout missing qty",
        "Review the count\nand the re-check",
        "Approve: accept,\nbackorder the rest", "Procurement: re-check\nFinance: pay received",
        "Reject: recount,\nquery the supplier", "Supplier: delivery\nquery",
        ("Rule 1: received more than 2% below the PO line -> SHORT_RECEIPT",
         "Rule 2: stock + open receipts + new order > 30,000 cells (fire-code room) -> STORAGE_LIMIT",
         "Approver: Warehouse Manager; the receiving clerk cannot approve the shortfall",
         "A shortage found by the re-check opens SUPPLIER_SHORTAGE for Procurement",
         "Cell targets are capped at the room limit in every plan run (never below ROP)")),
    Division(
        "Finance", "Finance: vendor bill and budget",
        ("AP clerk\n(kao.finance)", "Finance Manager"),
        ("Vendor bill", "message"),
        "Enter the draft\nvendor bill",
        "3-way match:\nbill vs received\nvs PO price",
        "Every line\nmatches?", ("yes", "no"),
        "Bill can\nbe posted",
        "Open MATCH_\nEXCEPTION;\nhold payment",
        "Review lines\nand variance",
        "Approve hold:\nask for credit note", "Supplier: corrected\nbill",
        "Reject: accept the\nvariance with note", "Procurement: update\nthe PO price",
        ("Rule 1 (3-way match): billed <= received, billed <= ordered, price within 2% of the PO",
         "Rule 2 (budget): committed spend this month + new RFQ > NT$3.5M -> BUDGET_OVERRUN",
         "Approver: Finance Manager, the second key on every emergency RFQ (dual control)",
         "A rejected budget case sends the supply case back to NEEDS_VERIFICATION",
         "Payment stays on hold until the case is closed; every decision is in audit_log")),
)


def end_message(s: Svg, cx: float, cy: float) -> None:
    """Message end event: thick circle with a filled envelope (the case is handed on)."""
    s.add(f'<circle cx="{cx}" cy="{cy}" r="15" fill="white" stroke="{INK}" stroke-width="4"/>'
          f'<rect x="{cx - 8}" y="{cy - 5.5}" width="16" height="11" fill="{INK}"/>'
          f'<polyline points="{cx - 8},{cy - 5.5} {cx},{cy + 1} {cx + 8},{cy - 5.5}" fill="none" stroke="white"/>')


def draw(d: Division) -> str:
    s = Svg(W, H)
    s.pool(100, 420, "Aerobike (Odoo 17 + system)")
    for y, h, label, fill in [(100, 110, d.lanes[0], "white"), (210, 150, "Planning system", SYS),
                              (360, 160, d.lanes[1], "white")]:
        s.lane(y, h, label, fill)
    t, sy, m = 155, 290, 440                        # lane centre lines
    s.start(150, t, d.start[0], d.start[1])
    s.task(195, t, d.first, w=150)
    s.flow((166, t), (195, t))
    s.task(200, sy, d.check, w=140, h=66)
    s.flow((270, t + 31), (270, sy - 33))
    s.gateway(430, sy, d.rule, label_dy=44)
    s.flow((340, sy), (405, sy))
    s.flow((430, sy - 25), (430, 232), (655, 232), label=d.branches[0], lx=438, ly=246)
    s.end(670, 232)
    s.text(692, 232, d.no_case.replace("\n", " "), 11, anchor="start")
    s.task(510, sy + 20, d.case, w=170, h=66)
    s.flow((455, sy), (480, sy), (480, sy + 20), (510, sy + 20), label=d.branches[1], lx=458, ly=sy - 10)
    s.task(530, m, d.review, w=150, h=66)
    s.flow((595, sy + 53), (595, m - 33))
    s.gateway(760, m)
    s.text(728, m - 16, "Decision", 11, anchor="end")
    s.flow((680, m), (735, m))
    s.task(850, m - 42, d.approve, w=170)
    s.flow((760, m - 25), (760, m - 42), (850, m - 42), label="approve", lx=770, ly=m - 54)
    s.task(850, m + 42, d.reject, w=170)
    s.flow((760, m + 25), (760, m + 42), (850, m + 42), label="reject", lx=770, ly=m + 56)
    end_message(s, 1180, m - 42)
    s.flow((1020, m - 42), (1165, m - 42))
    s.end(1080, m + 42)
    s.flow((1020, m + 42), (1065, m + 42))
    s.pool(550, 110, "Other units")                 # hand-off pool
    s.task(1090, 605, d.approve_to, w=180, h=62, size=11)
    s.message((1180, m - 27), (1180, 574))
    s.task(845, 605, d.reject_to, w=180, h=62, size=11)
    s.message((935, m + 73), (935, 574))
    s.note_box(40, 685, W - 80, "Rules and controls (regulation of this division)", list(d.notes), NAVY)
    subtitle = ("BPMN 2.0. Same case life cycle in every division; only the rule, the threshold and "
                "the approver change. Dashed arrows = hand-off to another unit.")
    return s.render(f"Division workflow - {d.name}", subtitle)


def main() -> None:
    out = Path(__file__).resolve().parent
    for d in DIVISIONS:
        (out / f"Division_{d.key}.svg").write_text(draw(d), encoding="utf-8")
    print("wrote", ", ".join(f"Division_{d.key}.svg" for d in DIVISIONS), "in", out)


if __name__ == "__main__":
    main()
