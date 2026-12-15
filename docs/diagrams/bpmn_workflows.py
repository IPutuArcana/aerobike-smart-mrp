"""Draw the as-is and to-be BPMN 2.0 workflows for the final report as SVG.

Run:  python docs/diagrams/bpmn_workflows.py      (writes AsIs_workflow.svg, ToBe_workflow.svg)

Notation (BPMN 2.0): pools and lanes; thin circle = start event, thick circle = end
event, double circle = intermediate event (envelope = message, clock = timer);
rounded box = task; diamond with X = exclusive gateway, with + = parallel gateway;
cylinder = data store; solid arrow = sequence flow (inside a pool); dashed arrow with
open circle = message flow (between pools). Red numbers = pain points (as-is), green
numbers = what the system changes (to-be).
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

INK, MUTED, NAVY, LANE = "#1E293B", "#475569", "#1F3A5F", "#DCE6F2"
RED, GREEN, SYS = "#C62828", "#2E7D32", "#EEF4FB"


class Svg:
    def __init__(self, width: int, height: int) -> None:
        self.w, self.h, self.parts = width, height, []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, size=13, anchor="middle", weight="normal", fill=INK, rotate=False):
        lines = s.split("\n")
        y0 = y - (len(lines) - 1) * size * 0.6
        tr = f' transform="rotate(-90 {x} {y})"' if rotate else ""
        for i, line in enumerate(lines):
            self.add(f'<text x="{x}" y="{y0 + i * size * 1.2 + size * 0.35:.1f}" font-size="{size}" '
                     f'text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"{tr}>'
                     f'{escape(line)}</text>')

    # ------------------------------------------------------------ containers
    def pool(self, y, h, label, x=40):
        w = self.w - 80
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white" stroke="{INK}" stroke-width="1.8"/>'
                 f'<rect x="{x}" y="{y}" width="40" height="{h}" fill="{NAVY}"/>')
        self.text(x + 20, y + h / 2, label, 14, weight="bold", fill="white", rotate=True)

    def lane(self, y, h, label, fill="white", x=80):
        w = self.w - 40 - x
        self.add(f'<rect x="{x + 40}" y="{y}" width="{w - 40}" height="{h}" fill="{fill}" stroke="#94A3B8"/>'
                 f'<rect x="{x}" y="{y}" width="40" height="{h}" fill="{LANE}" stroke="#94A3B8"/>')
        self.text(x + 20, y + h / 2, label, 12, weight="bold", fill=NAVY, rotate=True)

    # ------------------------------------------------------------ flow objects
    def task(self, x, cy, label, w=130, h=62, size=12):
        self.add(f'<rect x="{x}" y="{cy - h / 2}" width="{w}" height="{h}" rx="9" fill="white" '
                 f'stroke="{INK}" stroke-width="1.6"/>')
        self.text(x + w / 2, cy, label, size)

    def start(self, cx, cy, label="", kind=""):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="16" fill="white" stroke="{INK}" stroke-width="1.6"/>')
        self._marker(cx, cy, kind)
        if label:
            self.text(cx, cy + 32, label, 11, fill=MUTED)

    def end(self, cx, cy, label=""):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="15" fill="white" stroke="{INK}" stroke-width="4"/>')
        if label:
            self.text(cx, cy + 32, label, 11, fill=MUTED)

    def inter(self, cx, cy, label="", kind="message"):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="17" fill="white" stroke="{INK}" stroke-width="1.5"/>'
                 f'<circle cx="{cx}" cy="{cy}" r="13" fill="white" stroke="{INK}" stroke-width="1.5"/>')
        self._marker(cx, cy, kind)
        if label:
            self.text(cx, cy + 34, label, 11, fill=MUTED)

    def _marker(self, cx, cy, kind):
        if kind == "message":
            self.add(f'<rect x="{cx - 8}" y="{cy - 5.5}" width="16" height="11" fill="white" stroke="{INK}"/>'
                     f'<polyline points="{cx - 8},{cy - 5.5} {cx},{cy + 1} {cx + 8},{cy - 5.5}" fill="none" stroke="{INK}"/>')
        elif kind == "timer":
            self.add(f'<circle cx="{cx}" cy="{cy}" r="9" fill="white" stroke="{INK}"/>'
                     f'<polyline points="{cx},{cy - 6} {cx},{cy} {cx + 5},{cy + 2}" fill="none" stroke="{INK}"/>')

    def gateway(self, cx, cy, label="", kind="x", label_dy=-34):
        self.add(f'<polygon points="{cx},{cy - 25} {cx + 25},{cy} {cx},{cy + 25} {cx - 25},{cy}" '
                 f'fill="white" stroke="{INK}" stroke-width="1.6"/>')
        if kind == "x":
            self.add(f'<path d="M{cx - 8},{cy - 8} L{cx + 8},{cy + 8} M{cx + 8},{cy - 8} L{cx - 8},{cy + 8}" '
                     f'stroke="{INK}" stroke-width="3"/>')
        else:
            self.add(f'<path d="M{cx},{cy - 10} L{cx},{cy + 10} M{cx - 10},{cy} L{cx + 10},{cy}" '
                     f'stroke="{INK}" stroke-width="3"/>')
        if label:
            self.text(cx, cy + label_dy, label, 11, fill=MUTED)

    def store(self, x, cy, label, w=170):
        h = 56
        top = cy - h / 2
        self.add(f'<path d="M{x},{top + 8} L{x},{top + h - 8} A{w / 2},8 0 0 0 {x + w},{top + h - 8} '
                 f'L{x + w},{top + 8}" fill="white" stroke="{INK}" stroke-width="1.5"/>'
                 f'<ellipse cx="{x + w / 2}" cy="{top + 8}" rx="{w / 2}" ry="8" fill="white" stroke="{INK}" stroke-width="1.5"/>')
        self.text(x + w / 2, cy + 6, label, 11)

    # ------------------------------------------------------------ connectors
    def flow(self, *pts, label="", lx=None, ly=None):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polyline points="{p}" fill="none" stroke="{INK}" stroke-width="1.6" marker-end="url(#seq)"/>')
        if label:
            self.text(lx if lx is not None else pts[0][0] + 8, ly if ly is not None else pts[0][1] - 8,
                      label, 11, anchor="start", fill=MUTED)

    def message(self, *pts, label="", lx=None, ly=None):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polyline points="{p}" fill="none" stroke="{INK}" stroke-width="1.4" stroke-dasharray="7,5" '
                 f'marker-start="url(#msgStart)" marker-end="url(#msg)"/>')
        if label:
            self.text(lx if lx is not None else pts[0][0] + 8,
                      ly if ly is not None else (pts[0][1] + pts[-1][1]) / 2, label, 11, anchor="start", fill=MUTED)

    def badge(self, cx, cy, n, color):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="12" fill="{color}"/>')
        self.text(cx, cy, str(n), 12, weight="bold", fill="white")

    def note_box(self, x, y, w, title, rows, color):
        h = 34 + 22 * len(rows)
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white" stroke="{color}" stroke-width="1.5" rx="6"/>')
        self.text(x + 14, y + 18, title, 14, anchor="start", weight="bold", fill=color)
        for i, row in enumerate(rows):
            self.badge(x + 26, y + 44 + 22 * i, i + 1, color)
            self.text(x + 46, y + 44 + 22 * i, row, 12, anchor="start")

    def render(self, title, subtitle) -> str:
        defs = (f'<defs><marker id="seq" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
                f'<path d="M0,0 L10,5 L0,10 Z" fill="{INK}"/></marker>'
                f'<marker id="msg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" orient="auto">'
                f'<path d="M0,0 L10,5 L0,10 Z" fill="white" stroke="{INK}"/></marker>'
                f'<marker id="msgStart" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="7" markerHeight="7">'
                f'<circle cx="5" cy="5" r="4" fill="white" stroke="{INK}"/></marker></defs>')
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" font-family="Segoe UI, Arial, sans-serif">{defs}'
                f'<rect width="{self.w}" height="{self.h}" fill="white"/>')
        titles = (f'<text x="40" y="48" font-size="28" font-weight="bold" fill="{NAVY}">{escape(title)}</text>'
                  f'<text x="40" y="78" font-size="15" fill="{MUTED}">{escape(subtitle)}</text>')
        return head + titles + "\n".join(self.parts) + "</svg>"


# ======================================================================= AS-IS

def as_is() -> str:
    s = Svg(2000, 1120)
    s.pool(100, 110, "Supplier")
    s.pool(240, 650, "Aerobike plant")
    for label, y, h in [("Sales", 240, 120), ("Production\nplanner", 360, 130),
                        ("Procurement\n(buyer)", 490, 150), ("Warehouse", 640, 120), ("Finance", 760, 130)]:
        s.lane(y, h, label)
    cy = {"sup": 155, "sales": 300, "plan": 425, "buy": 565, "wh": 700, "fin": 825}

    # once a year: min / max set by hand
    s.start(180, cy["plan"], "Once a year", "timer")
    s.task(220, cy["plan"], "Set min / max\nby hand in Odoo")
    s.flow((196, cy["plan"]), (220, cy["plan"]))
    s.end(390, cy["plan"])
    s.flow((350, cy["plan"]), (375, cy["plan"]))
    s.badge(226, cy["plan"] - 36, 1, RED)

    # every month: forecast by e-mail and Excel, stock checked by hand
    s.start(450, cy["sales"], "Month end", "timer")
    s.task(490, cy["sales"], "Collect orders,\ne-mail forecast\nspreadsheet")
    s.flow((466, cy["sales"]), (490, cy["sales"]))
    s.task(490, cy["plan"], "Re-key forecast\ninto Excel plan")
    s.flow((555, cy["sales"] + 31), (555, cy["plan"] - 31))
    s.badge(496, cy["plan"] - 36, 2, RED)
    s.task(660, cy["plan"], "Check stock by\nhand against the\nyearly min")
    s.flow((620, cy["plan"]), (660, cy["plan"]))
    s.gateway(850, cy["plan"], "Below min?")
    s.flow((790, cy["plan"]), (825, cy["plan"]))
    s.end(960, cy["plan"], "No order")
    s.flow((875, cy["plan"]), (945, cy["plan"]), label="no", lx=885, ly=cy["plan"] - 10)
    s.task(785, cy["buy"], "Create PO,\nqty by experience;\nOK by chat")
    s.flow((850, cy["plan"] + 25), (850, cy["buy"] - 31), label="yes", lx=858, ly=cy["plan"] + 45)
    s.badge(791, cy["buy"] - 36, 4, RED)

    # supplier confirms, then the delivery slips
    s.task(1000, cy["sup"], "Confirm order")
    s.message((915, cy["buy"] - 10), (1065, cy["buy"] - 10), (1065, cy["sup"] + 31),
              label="PO (e-mail)", lx=1073, ly=cy["sup"] + 70)
    s.task(1180, cy["sup"], "Delivery slips\n(lead time\n25 to 45 days)")
    s.flow((1130, cy["sup"]), (1180, cy["sup"]))
    s.inter(1245, cy["buy"], "Delay e-mail\narrives days later")
    s.message((1245, cy["sup"] + 31), (1245, cy["buy"] - 17))
    s.badge(1275, cy["buy"] - 30, 3, RED)
    s.task(1310, cy["buy"], "Phone supplier,\nupdate Excel")
    s.flow((1262, cy["buy"]), (1310, cy["buy"]))
    s.gateway(1500, cy["buy"], "Line affected?", label_dy=40)
    s.flow((1440, cy["buy"]), (1475, cy["buy"]))
    s.task(1435, cy["plan"], "Reschedule line\n(often after it\nhas stopped)")
    s.flow((1500, cy["buy"] - 25), (1500, cy["plan"] + 31), label="yes", lx=1508, ly=cy["buy"] - 45)
    s.badge(1441, cy["plan"] - 36, 6, RED)
    s.end(1620, cy["plan"])
    s.flow((1565, cy["plan"]), (1605, cy["plan"]))
    s.end(1590, cy["buy"])
    s.flow((1525, cy["buy"]), (1575, cy["buy"]), label="no", lx=1533, ly=cy["buy"] - 10)

    # goods arrive, bill is paid
    s.task(1660, cy["sup"], "Ship goods\nand bill")
    s.flow((1310, cy["sup"]), (1660, cy["sup"]))
    s.task(1660, cy["wh"], "Receive, count;\nshortage noted\non paper")
    s.message((1725, cy["sup"] + 31), (1725, cy["wh"] - 31), label="goods", lx=1733, ly=cy["buy"] + 40)
    s.badge(1666, cy["wh"] - 36, 5, RED)
    s.task(1660, cy["fin"], "Enter and pay\nsupplier bill")
    s.flow((1725, cy["wh"] + 31), (1725, cy["fin"] - 31))
    s.badge(1666, cy["fin"] - 36, 7, RED)
    s.end(1860, cy["fin"], "Paid")
    s.flow((1790, cy["fin"]), (1845, cy["fin"]))

    s.note_box(40, 910, 1920, "Pain points in the current process (assumed for the case; 1 and 3 come from the case brief)", [
        "Min / max set once a year by hand: too low in summer (stock-outs, idle line), too high in winter (cash tied up).",
        "The sales forecast travels as an e-mailed spreadsheet and is typed again into Excel: errors, no version, no data checks.",
        "A supplier delay is found days later by e-mail; nobody re-checks the shortage until someone notices.",
        "PO quantity by experience and approval by chat: no rule, no record of who approved what.",
        "Short receipts are noted on paper; Purchasing and Finance are not told.",
        "Production hears about a shortage when the line stops.",
        "The bill is paid without a 3-way match (PO, receipt, bill); in standard Odoo a buyer can also enter bills.",
    ], RED)
    return s.render("As-is workflow: replenishment of e-bike parts before the system (Aerobike)",
                    "BPMN 2.0. Manual planning, e-mail and Excel: one department finds a problem and the others hear about it late.")


# ======================================================================= TO-BE

def to_be() -> str:
    s = Svg(2640, 1410)
    s.pool(100, 110, "Supplier")
    s.pool(240, 860, "Aerobike plant (Odoo 17 + planning system)")
    for label, y, h, fill in [("Sales", 240, 110, "white"), ("Planning system\n(bot + AI agent)", 350, 250, SYS),
                              ("Production\nplanner", 600, 110, "white"),
                              ("Procurement\n(buyer, manager)", 710, 130, "white"),
                              ("Warehouse", 840, 120, "white"), ("Finance", 960, 140, "white")]:
        s.lane(y, h, label, fill)
    cy = {"sup": 155, "sales": 295, "runA": 415, "runB": 540, "plan": 655, "proc": 775, "wh": 900, "fin": 1030}

    # Sales -> Production: a large order becomes a DEMAND_SPIKE case
    s.start(180, cy["sales"], "Large order")
    s.task(220, cy["sales"], "Enter sales\norder in Odoo")
    s.flow((196, cy["sales"]), (220, cy["sales"]))
    s.task(220, cy["runB"], "Detect large order\n(> 25% of monthly\nforecast), open case")
    s.flow((285, cy["sales"] + 31), (285, cy["runB"] - 31))
    s.task(220, cy["plan"], "Approve\nDEMAND_SPIKE,\nadjust MO")
    s.flow((285, cy["runB"] + 31), (285, cy["plan"] - 31))
    s.end(392, cy["plan"])
    s.flow((350, cy["plan"]), (377, cy["plan"]))

    # monthly planning run
    s.start(440, cy["runA"], "1st of month", "timer")
    s.task(480, cy["runA"], "Check data\nquality (6 checks)")
    s.flow((456, cy["runA"]), (480, cy["runA"]))
    s.gateway(665, cy["runA"], "Data OK?")
    s.flow((610, cy["runA"]), (640, cy["runA"]))
    s.task(600, cy["plan"], "Fix data\n(DATA_QUALITY\ncase), re-run")
    s.flow((665, cy["runA"] + 25), (665, cy["plan"] - 31), label="no", lx=673, ly=cy["runA"] + 45)
    s.flow((600, cy["plan"]), (545, cy["plan"]), (545, cy["runA"] + 31))
    s.task(720, cy["runA"], "Forecast demand\n(Prophet +\nbaselines)")
    s.flow((690, cy["runA"]), (720, cy["runA"]), label="yes", lx=688, ly=cy["runA"] - 12)
    s.task(880, cy["runA"], "Compute SS, ROP,\ntarget; write\nmin / max to Odoo")
    s.flow((850, cy["runA"]), (880, cy["runA"]))
    s.badge(886, cy["runA"] - 36, 1, GREEN)
    s.task(1040, cy["runA"], "AI agent drafts\nMOs and RFQs\n(draft only)")
    s.flow((1010, cy["runA"]), (1040, cy["runA"]))
    s.badge(1046, cy["runA"] - 36, 2, GREEN)
    s.gateway(1225, cy["runA"], kind="+")
    s.flow((1170, cy["runA"]), (1200, cy["runA"]))
    s.task(1160, cy["plan"], "Confirm draft\nwork orders")
    s.flow((1225, cy["runA"] + 25), (1225, cy["plan"] - 31))
    s.end(1330, cy["plan"])
    s.flow((1290, cy["plan"]), (1315, cy["plan"]))
    s.task(1300, cy["proc"], "Review and send\ndraft RFQs")
    s.flow((1250, cy["runA"]), (1365, cy["runA"]), (1365, cy["proc"] - 31))
    s.end(1470, cy["proc"])
    s.flow((1430, cy["proc"]), (1455, cy["proc"]))

    # between runs: the supplier changes a date
    s.task(1500, cy["sup"], "Change delivery\ndate")
    s.inter(1565, cy["runB"], "PO date change found\n(next events check)")
    s.message((1565, cy["sup"] + 31), (1565, cy["runB"] - 17))
    s.badge(1595, cy["runB"] - 30, 3, GREEN)
    s.task(1610, cy["runB"], "Re-check shortage;\nAI explains,\ncites sources", w=140)
    s.flow((1582, cy["runB"]), (1610, cy["runB"]))
    s.gateway(1800, cy["runB"], "Shortage?", label_dy=36)
    s.flow((1750, cy["runB"]), (1775, cy["runB"]))
    s.end(1800, cy["runA"])
    s.text(1824, cy["runA"], "Closed,\nno action", 11, anchor="start", fill=MUTED)
    s.flow((1800, cy["runB"] - 25), (1800, cy["runA"] + 15), label="no", lx=1808, ly=cy["runB"] - 45)
    s.task(1735, cy["proc"], "Manager approves\ncase (Odoo login,\nrole from Odoo)")
    s.flow((1825, cy["runB"]), (1845, cy["runB"]), (1845, cy["proc"] - 50), (1800, cy["proc"] - 50),
           (1800, cy["proc"] - 31), label="yes", lx=1830, ly=cy["runB"] - 12)
    s.badge(1741, cy["proc"] - 36, 4, GREEN)
    s.gateway(1925, cy["proc"], "Over budget\nlimit?", label_dy=-42)
    s.flow((1865, cy["proc"]), (1900, cy["proc"]))
    s.task(1860, cy["fin"], "Finance manager\napproves budget\n(second key)")
    s.flow((1925, cy["proc"] + 25), (1925, cy["fin"] - 31), label="yes", lx=1933, ly=cy["proc"] + 45)
    s.task(1990, cy["runB"], "Create draft RFQ\nfor the approved\nquantity")
    s.flow((1950, cy["proc"]), (2010, cy["proc"]), (2010, cy["runB"] + 31), label="no", lx=1956, ly=cy["proc"] - 10)
    s.flow((1990, cy["fin"]), (2080, cy["fin"]), (2080, cy["runB"] + 31))

    # PO approval in Odoo, delivery, receipt, 3-way match
    s.task(2150, cy["proc"], "Buyer confirms;\nPO waits\n'To Approve'")
    s.flow((2120, cy["runB"]), (2215, cy["runB"]), (2215, cy["proc"] - 31))
    s.task(2310, cy["proc"], "Manager approves\nPO in Odoo\n(two-step)")
    s.flow((2280, cy["proc"]), (2310, cy["proc"]))
    s.badge(2316, cy["proc"] - 36, 5, GREEN)
    s.task(2310, cy["sup"], "Ship goods\nand bill")
    s.message((2375, cy["proc"] - 31), (2375, cy["sup"] + 31), label="PO", lx=2383, ly=cy["runA"])
    s.task(2470, cy["wh"], "Receive; short?\nSHORT_RECEIPT\ncase")
    s.message((2440, cy["sup"]), (2535, cy["sup"]), (2535, cy["wh"] - 31), label="goods", lx=2543, ly=cy["runA"])
    s.task(2470, cy["fin"], "3-way match;\nmismatch holds\npayment")
    s.flow((2535, cy["wh"] + 31), (2535, cy["fin"] - 31))
    s.badge(2476, cy["fin"] - 36, 6, GREEN)
    s.end(2420, cy["fin"])
    s.text(2420, cy["fin"] + 32, "Paid or held", 11, fill=MUTED)
    s.flow((2470, cy["fin"]), (2435, cy["fin"]))

    # data stores
    s.store(140, 1150, "Odoo 17 (PostgreSQL)\nsales, stock, POs, MOs")
    s.store(340, 1150, "Audit log\n(append-only)")
    s.text(540, 1150, "Every step reads and writes Odoo through an allowlisted gateway;\n"
           "every decision, refusal and AI call is written to the audit log.", 12, anchor="start", fill=MUTED)

    s.note_box(40, 1200, 2560, "What changes (to-be); compare with the numbered pain points in the as-is diagram", [
        "Min / max recomputed every month from the forecast and real lead times (was: once a year by hand).",
        "The AI agent prepares DRAFT work orders and RFQs through fixed tools; it never confirms, approves or pays.",
        "A supplier date change is found at the next events check (planned every 15 min) and the shortage is re-checked with sources (was: e-mail days later).",
        "Only the owning manager decides a case: Odoo login, role read from Odoo groups, IT admin and dual-role logins refused, every step logged.",
        "Odoo two-step PO approval: a PO from the buyer or the bot waits for a Purchase Manager; Finance is a second key over budget.",
        "Warehouse short receipts and Finance 3-way match open cases; purchasing staff cannot enter or pay bills (separation of duties).",
    ], GREEN)
    return s.render("To-be workflow: AI-assisted dynamic planning across five divisions (Aerobike)",
                    "BPMN 2.0. The system plans and drafts; people in each division approve; Odoo enforces who may do what. Timers show the planned schedule; in the prototype plan and events are started by command.")


def main() -> None:
    out = Path(__file__).resolve().parent
    (out / "AsIs_workflow.svg").write_text(as_is(), encoding="utf-8")
    (out / "ToBe_workflow.svg").write_text(to_be(), encoding="utf-8")
    print("wrote", out / "AsIs_workflow.svg", "and", out / "ToBe_workflow.svg")


if __name__ == "__main__":
    main()
