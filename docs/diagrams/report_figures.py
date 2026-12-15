"""Draw the ERD (crow's foot) and the 'where AI sits' figure for the final report as SVG.

Run:  python docs/diagrams/report_figures.py      (writes ERD.svg and AI_position.svg)

ERD notation (crow's foot): two bars = exactly one, bar + circle = zero or one, crow's foot +
circle = zero or many. PK primary key, FK foreign key, UQ unique, LK logical key: a reference
to a record in the other database (Odoo's PostgreSQL vs our SQLite planning store). An LK cannot
be a real foreign key across two databases, so the code checks it. Only the columns this
project reads or writes are shown; the names are the PostgreSQL / SQLite table names.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bpmn_workflows import INK, MUTED, NAVY, Svg

TEAL, GREY_HEAD, LK_COL = "#2A7F8F", "#5F7A94", "#8E44AD"
AI_FILL, AI_LINE = "#F3E8FD", "#7B2CBF"
RULE_FILL, HUMAN_FILL, HUMAN_LINE, ODOO_FILL, ODOO_LINE = "#EAF1F8", "#FFF4E5", "#C77700", "#E8F5E9", "#2E7D32"
ROW, HEAD = 24, 32
KIND_STYLE = {"rule": (RULE_FILL, NAVY), "ai": (AI_FILL, AI_LINE), "human": (HUMAN_FILL, HUMAN_LINE),
              "odoo": (ODOO_FILL, ODOO_LINE)}


# ======================================================================= ERD

@dataclass(frozen=True)
class Entity:
    name: str
    x: float
    y: float
    rows: tuple[tuple[str, str], ...]         # (tag, column)
    w: float = 230
    head: str = NAVY

    @property
    def h(self) -> float:
        return HEAD + ROW * len(self.rows)

    def top(self, dx: float | None = None) -> tuple[float, float]:
        return (self.x + (self.w / 2 if dx is None else dx), self.y)

    def bottom(self, dx: float | None = None) -> tuple[float, float]:
        return (self.x + (self.w / 2 if dx is None else dx), self.y + self.h)

    def left(self, row: int) -> tuple[float, float]:
        return (self.x, self.y + HEAD + ROW * row + ROW / 2)

    def right(self, row: int) -> tuple[float, float]:
        return (self.x + self.w, self.y + HEAD + ROW * row + ROW / 2)


def draw_entity(s: Svg, e: Entity) -> None:
    s.add(f'<rect x="{e.x}" y="{e.y}" width="{e.w}" height="{e.h}" fill="white" stroke="{e.head}" stroke-width="1.6"/>'
          f'<rect x="{e.x}" y="{e.y}" width="{e.w}" height="{HEAD}" fill="{e.head}"/>')
    s.text(e.x + e.w / 2, e.y + HEAD / 2, e.name, 14, weight="bold", fill="white")
    for i, (tag, col) in enumerate(e.rows):
        cy = e.y + HEAD + ROW * i + ROW / 2
        if i > 0 and e.rows[i - 1][0].startswith("PK") and not tag.startswith("PK"):
            s.add(f'<line x1="{e.x}" y1="{cy - ROW / 2}" x2="{e.x + e.w}" y2="{cy - ROW / 2}" stroke="{e.head}"/>')
        color = {"PK": NAVY, "FK": TEAL, "LK": LK_COL, "UQ": MUTED}.get(tag.split(",")[0], MUTED)
        if tag:
            s.text(e.x + 8, cy, tag, 10, anchor="start", weight="bold", fill=color)
        s.text(e.x + 52, cy, col, 12, anchor="start", weight="bold" if tag.startswith("PK") else "normal",
               fill=LK_COL if tag == "LK" else INK)


def _end(s: Svg, x: float, y: float, d: tuple[int, int], kind: str) -> None:
    """Crow's-foot symbol at (x, y) on an entity edge; d points from the line into the entity."""
    dx, dy = d
    px, py = -dy, dx

    def at(t, off=0.0):
        return x - dx * t + px * off, y - dy * t + py * off

    def bar(t):
        (x1, y1), (x2, y2) = at(t, -7), at(t, 7)
        s.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{INK}" stroke-width="1.6"/>')

    def circle(t):
        cx, cy = at(t)
        s.add(f'<circle cx="{cx}" cy="{cy}" r="5" fill="white" stroke="{INK}" stroke-width="1.5"/>')

    def crow():
        ax, ay = at(14)
        for off in (-8, 0, 8):
            bx, by = at(0, off)
            s.add(f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="{INK}" stroke-width="1.6"/>')

    if kind == "one":
        bar(8)
        bar(14)
    elif kind == "zero_one":
        bar(8)
        circle(20)
    elif kind == "zero_many":
        crow()
        circle(20)


def _direction(a: tuple[float, float], b: tuple[float, float]) -> tuple[int, int]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) >= abs(dy):
        return (1 if dx > 0 else -1, 0)
    return (0, 1 if dy > 0 else -1)


def rel(s: Svg, pts: list[tuple[float, float]], start: str, end: str, label: str = "",
        lxy: tuple[float, float] | None = None) -> None:
    p = " ".join(f"{x},{y}" for x, y in pts)
    s.add(f'<polyline points="{p}" fill="none" stroke="{INK}" stroke-width="1.5"/>')
    _end(s, *pts[0], _direction(pts[1], pts[0]), start)
    _end(s, *pts[-1], _direction(pts[-2], pts[-1]), end)
    if label and lxy:
        s.text(*lxy, label, 11, anchor="start", fill=TEAL)


def rel_h(s: Svg, parent: Entity, child: Entity, child_row: int, start: str = "one", end: str = "zero_many",
          label: str = "", lxy: tuple[float, float] | None = None) -> None:
    """Side-by-side tables: a straight line at the child's FK row, or one elbow if the parent is too short."""
    on_left = parent.x < child.x
    cx, cy = child.left(child_row) if on_left else child.right(child_row)
    px = parent.x + parent.w if on_left else parent.x
    if parent.y + HEAD <= cy <= parent.y + parent.h - 4:
        rel(s, [(px, cy), (cx, cy)], start, end, label, lxy)
        return
    py = parent.y + parent.h - ROW / 2
    mx = (px + cx) / 2
    rel(s, [(px, py), (mx, py), (mx, cy), (cx, cy)], start, end, label, lxy)


def _odoo_entities(C: list[int], R: list[int]) -> dict[str, Entity]:
    return {
        "partner": Entity("res_partner", C[0], R[0], (("PK", "id"), ("", "name"))),
        "supinfo": Entity("product_supplierinfo", C[1], R[0], (("PK", "id"), ("FK", "product_tmpl_id"), ("FK", "partner_id"),
                                                                ("", "delay  (lead days)"), ("", "min_qty"), ("", "price"))),
        "tmpl": Entity("product_template", C[2], R[0], (("PK", "id"), ("", "name"))),
        "bom": Entity("mrp_bom", C[3], R[0], (("PK", "id"), ("FK", "product_tmpl_id"), ("", "product_qty"), ("", "produce_delay"))),
        "bomline": Entity("mrp_bom_line", C[4], R[0], (("PK", "id"), ("FK", "bom_id"), ("FK", "product_id"), ("", "product_qty"))),
        "so": Entity("sale_order", C[0], R[1], (("PK", "id"), ("FK", "partner_id"), ("FK", "user_id"), ("", "date_order"), ("", "state"))),
        "sol": Entity("sale_order_line", C[1], R[1], (("PK", "id"), ("FK", "order_id"), ("FK", "product_id"), ("", "product_uom_qty"))),
        "prod": Entity("product_product", C[2], R[1], (("PK", "id"), ("FK", "product_tmpl_id"), ("UQ", "default_code"), ("", "standard_price"))),
        "mo": Entity("mrp_production", C[3], R[1], (("PK", "id"), ("FK", "product_id"), ("FK", "bom_id"), ("", "product_qty"),
                                                     ("", "state  (draft only)"), ("", "origin  (run id)"))),
        "op": Entity("stock_warehouse_orderpoint", C[4], R[1], (("PK", "id"), ("FK", "product_id"), ("", "product_min_qty  (ROP)"),
                                                                 ("", "product_max_qty  (Target)"), ("", "trigger  (manual)")), w=250),
        "po": Entity("purchase_order", C[0], R[2], (("PK", "id"), ("FK", "partner_id"), ("FK", "user_id"), ("", "state"),
                                                     ("", "date_approve"), ("", "origin  (run / case)"))),
        "pol": Entity("purchase_order_line", C[1], R[2], (("PK", "id"), ("FK", "order_id"), ("FK", "product_id"), ("", "product_qty"),
                                                          ("", "price_unit"), ("", "date_planned"))),
        "move": Entity("stock_move", C[2], R[2], (("PK", "id"), ("FK", "product_id"), ("FK", "purchase_line_id"), ("", "quantity"),
                                                  ("", "date"), ("", "state"))),
        "quant": Entity("stock_quant", C[3], R[2], (("PK", "id"), ("FK", "product_id"), ("", "quantity"), ("", "reserved_quantity"))),
        "aml": Entity("account_move_line", C[4], R[2], (("PK", "id"), ("FK", "move_id"), ("FK", "product_id"), ("FK", "purchase_line_id"),
                                                        ("", "quantity"), ("", "price_unit"))),
        "am": Entity("account_move", C[5], R[2], (("PK", "id"), ("FK", "partner_id"), ("", "move_type  (in_invoice)"), ("", "state"),
                                                 ("", "ref"))),
        "users": Entity("res_users", C[0], R[3], (("PK", "id"), ("UQ", "login"))),
        "rel": Entity("res_groups_users_rel", C[1], R[3], (("PK,FK", "uid"), ("PK,FK", "gid")), head=GREY_HEAD),
        "groups": Entity("res_groups", C[2], R[3], (("PK", "id"), ("", "name  (access group)"))),
    }


def _store_entities(P: list[int], R: list[int]) -> dict[str, Entity]:
    w = 275
    return {
        "run": Entity("plan_run", P[0], R[0], (("PK", "run_id"), ("", "as_of"), ("", "data_snapshot_at"), ("", "status"),
                                               ("", "params_json")), w=w, head=TEAL),
        "item": Entity("item_plan", P[1], R[0], (("PK,FK", "run_id"), ("PK", "code"), ("LK", "code -> product.default_code"),
                                                 ("", "kind  (make / buy)"), ("", "safety_stock, rop, target"),
                                                 ("", "order_qty"), ("", "sources_json  (lineage)")), w=w, head=TEAL),
        "event": Entity("processed_event", P[2], R[0], (("PK", "event_id"), ("", "received_at")), w=w, head=TEAL),
        "draft": Entity("draft_order", P[0], R[1], (("PK", "id"), ("FK", "run_id"), ("LK", "odoo_id -> MO / PO id"), ("", "odoo_model"),
                                                    ("", "code"), ("", "qty, value_twd"), ("UQ", "(run_id, code, source)")),
                        w=w, head=TEAL),
        "case": Entity("exception_case", P[1], R[1], (("PK", "id"), ("UQ", "case_key"), ("", "kind, severity, status"),
                                                      ("LK", "product_code -> default_code"), ("", "shortage_qty"),
                                                      ("", "evidence_json, ai_note"), ("LK", "decided_by -> res_users.login"),
                                                      ("", "version  (lock)")), w=w, head=TEAL),
        "audit": Entity("audit_log", P[2], R[1], (("PK", "id"), ("", "at"), ("LK", "actor -> res_users.login"), ("", "event"),
                                                  ("FK", "case_id  (nullable)"), ("", "detail_json")), w=w, head=TEAL),
        "snap": Entity("po_snapshot", P[0], R[2] + 60, (("PK", "po_line_id"), ("LK", "po_line_id -> PO line id"),
                                                        ("", "date_planned"), ("", "product_qty")), w=w, head=TEAL),
    }


def _odoo_relationships(s: Svg, e: dict[str, Entity], C: list[int], R: list[int]) -> None:
    rel_h(s, e["partner"], e["supinfo"], 2)
    rel_h(s, e["tmpl"], e["supinfo"], 1, label="seller_ids", lxy=(C[1] + 234, R[0] + 52))
    rel_h(s, e["tmpl"], e["bom"], 1)
    rel_h(s, e["bom"], e["bomline"], 1)
    rel(s, [e["tmpl"].bottom(), e["prod"].top()], "one", "zero_many")
    rel(s, [e["prod"].top(200), (C[2] + 200, 400), (C[4] + 115, 400), e["bomline"].bottom(115)], "one", "zero_many",
        "component", (C[4] + 122, 392))
    rel_h(s, e["so"], e["sol"], 1)
    rel_h(s, e["prod"], e["sol"], 2)
    rel(s, [e["partner"].bottom(60), e["so"].top(60)], "one", "zero_many")
    rel_h(s, e["prod"], e["mo"], 1)
    rel(s, [e["bom"].bottom(), e["mo"].top()], "one", "zero_many")
    rel(s, [e["prod"].bottom(210), (C[2] + 210, 690), (C[4] + 60, 690), e["op"].bottom(60)], "one", "zero_many")
    rel(s, [e["prod"].bottom(80), e["move"].top(80)], "one", "zero_many")
    rel(s, [e["prod"].bottom(130), (C[2] + 130, 750), (C[3] + 115, 750), e["quant"].top()], "one", "zero_many")
    rel(s, [e["prod"].bottom(170), (C[2] + 170, 720), (C[4] + 115, 720), e["aml"].top()], "one", "zero_many")
    rel(s, [e["prod"].bottom(30), (C[2] + 30, 735), (C[1] + 115, 735), e["pol"].top()], "one", "zero_many")
    rel_h(s, e["po"], e["pol"], 1)
    rel(s, [e["partner"].left(0), (46, e["partner"].left(0)[1]), (46, e["po"].left(1)[1]), e["po"].left(1)], "one", "zero_many")
    rel_h(s, e["pol"], e["move"], 2, start="zero_one")
    rel(s, [e["pol"].bottom(), (C[1] + 115, 1060), (C[4] + 115, 1060), e["aml"].bottom()], "zero_one", "zero_many",
        "purchase_line_id (3-way match)", (C[2] + 20, 1052))
    rel_h(s, e["am"], e["aml"], 1)
    rel_h(s, e["users"], e["rel"], 0)
    rel_h(s, e["groups"], e["rel"], 1)


def _erd_legend(s: Svg, lx: float, ly: float) -> None:
    s.text(lx, ly, "Crow's foot notation", 14, anchor="start", weight="bold", fill=NAVY)
    for i, (kind, text) in enumerate([("one", "exactly one"), ("zero_one", "zero or one"), ("zero_many", "zero or many")]):
        y = ly + 30 + 28 * i
        s.add(f'<line x1="{lx}" y1="{y}" x2="{lx + 60}" y2="{y}" stroke="{INK}" stroke-width="1.5"/>')
        _end(s, lx, y, (-1, 0), kind)
        s.text(lx + 75, y, text, 12, anchor="start")
    keys = [("PK", NAVY, "primary key"), ("FK", TEAL, "foreign key"), ("UQ", MUTED, "unique"),
            ("LK", LK_COL, "logical key into the other database (checked in code)")]
    for i, (tag, col, text) in enumerate(keys):
        y = ly + 125 + 24 * i
        s.text(lx, y, tag, 11, anchor="start", weight="bold", fill=col)
        s.text(lx + 34, y, text, 12, anchor="start")


def erd() -> str:
    s = Svg(2900, 1400)
    C = [60, 360, 660, 960, 1260, 1560]
    R = [150, 450, 780, 1110]
    P = [1925, 2245, 2565]
    odoo, store = _odoo_entities(C, R), _store_entities(P, R)

    s.add(f'<rect x="40" y="104" width="1790" height="1170" fill="none" stroke="{NAVY}" stroke-dasharray="8,5" rx="8"/>')
    s.text(60, 124, "Odoo 17 on PostgreSQL 15 (system of record): the planning system reads these tables and writes "
                    "only draft MOs, draft RFQs and orderpoint min / max", 14, anchor="start", weight="bold", fill=NAVY)
    s.add(f'<rect x="1900" y="104" width="990" height="1170" fill="none" stroke="{TEAL}" stroke-dasharray="8,5" rx="8"/>')
    s.text(1920, 124, "Planning store (SQLite, our own database)", 14, anchor="start", weight="bold", fill=TEAL)

    _odoo_relationships(s, odoo, C, R)
    s.text(C[0], R[3] + 104, "res_users.id is the user_id on sale_order and purchase_order (lines not drawn).\n"
                             "Group membership decides what each login may do (SECURITY.md).", 11, anchor="start", fill=MUTED)
    rel_h(s, store["run"], store["item"], 0)
    rel(s, [store["run"].bottom(), store["draft"].top()], "one", "zero_many")
    rel_h(s, store["case"], store["audit"], 4, start="zero_one")
    for ent in list(odoo.values()) + list(store.values()):
        draw_entity(s, ent)

    _erd_legend(s, 2260, 1010)
    s.text(1940, R[2] + 260, "audit_log is append-only: SQLite triggers refuse\nUPDATE and DELETE.\n"
                             "exception_case.version: optimistic locking.\n"
                             "processed_event and case_key: one case per event.\n"
                             "sources_json: the Odoo record ids behind\nevery planning number.",
           12, anchor="start", fill=MUTED)
    s.text(60, 1310, "The BOM loop: an mrp_bom_line's component is a product_product that can have its own mrp_bom "
                     "(through product_template); following that loop is the BOM explosion.", 13, anchor="start")
    s.text(60, 1336, "Names are PostgreSQL / SQLite tables (model purchase.order = table purchase_order). "
                     "Only columns this project uses are shown.", 13, anchor="start")
    return s.render("Database design: Odoo tables used and the planning store (crow's foot ERD)",
                    "Extends the midterm ERD with purchasing, stock, invoicing, users and groups, and our own planning store.")


# ======================================================================= AI POSITION

def box(s: Svg, x, y, w, h, label, kind="rule", size=12):
    fill, line = KIND_STYLE[kind]
    sw = 2.6 if kind == "ai" else 1.5
    s.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{line}" stroke-width="{sw}"/>')
    s.text(x + w / 2, y + h / 2, label, size)


def arrow(s: Svg, *pts, label="", lxy=None, color=INK, dash=False):
    p = " ".join(f"{x},{y}" for x, y in pts)
    d = ' stroke-dasharray="6,4"' if dash else ""
    s.add(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="1.7"{d} marker-end="url(#seq)"/>')
    if label:
        x, y = lxy if lxy else (pts[0][0] + 8, (pts[0][1] + pts[-1][1]) / 2)
        s.text(x, y, label, 11, anchor="start", fill=MUTED)


def _band(s: Svg, y: float, h: float, label: str, fill: str, line: str) -> None:
    s.add(f'<rect x="40" y="{y}" width="2320" height="{h}" fill="{fill}" stroke="{line}" rx="8"/>'
          f'<rect x="40" y="{y}" width="34" height="{h}" fill="{line}" rx="6"/>')
    s.text(57, y + h / 2, label, 13, weight="bold", fill="white", rotate=True)


def _bands(s: Svg) -> None:
    _band(s, 105, 140, "Odoo 17", "#F6FBF6", ODOO_LINE)
    _band(s, 310, 560, "Planning system (Python, runs as aerobike.bot)", "#FAFCFE", NAVY)
    _band(s, 890, 150, "People", "#FFFBF3", HUMAN_LINE)
    s.add('<line x1="40" y1="290" x2="2360" y2="290" stroke="#C62828" stroke-width="2.5" stroke-dasharray="12,6"/>')
    s.text(215, 262, "OdooGateway = trust boundary", 12, anchor="start", weight="bold", fill="#C62828")
    s.text(215, 278, "only reads, orderpoint min / max and DRAFT orders (tagged with the run id) cross; blocked calls are logged",
           11, anchor="start", fill="#C62828")
    box(s, 120, 145, 330, 80, "Sales orders, stock moves and quants,\nPOs, BOMs, supplier lead times, bills", "odoo")
    box(s, 1020, 145, 300, 80, "Reorder rules\n(min = ROP, max = Target)", "odoo")
    box(s, 1560, 145, 300, 80, "DRAFT work orders and\nDRAFT RFQs (origin = run id)", "odoo")
    box(s, 1960, 145, 330, 80, "PO date changes, large orders,\nreceipts, vendor bills", "odoo")


def _monthly_row(s: Svg, y1: float, h: float) -> None:
    s.text(340, y1 - 16, "Monthly planning run (plan)", 13, anchor="start", weight="bold", fill=MUTED)
    steps = [(110, 200, "Snapshot of\nOdoo data", "rule"),
             (350, 210, "6 data-quality\nchecks; stop if\nblocking", "rule"),
             (600, 250, "AI 1: forecast\nProphet vs 3 baselines,\nlowest MAPE wins", "ai"),
             (900, 210, "Formulas: BOM\nexplosion, SS, ROP,\nTarget", "rule"),
             (1160, 210, "Netting:\nrequirement list", "rule"),
             (1420, 250, "AI 2: LangGraph agent\nwith Gemini picks\nthe next tool", "ai"),
             (1730, 230, "6 allowlisted tools,\nPydantic checks,\nmax 40 steps", "rule")]
    for x, w, lab, kind in steps:
        box(s, x, y1, w, h, lab, kind)
    for (x, w, _, _), (nx, _, _, _) in zip(steps, steps[1:]):
        arrow(s, (x + w, y1 + h / 2), (nx, y1 + h / 2))
    arrow(s, (195, 225), (195, y1), label="read", lxy=(203, 335))
    arrow(s, (1005, y1), (1005, 300), (1170, 300), (1170, 225), label="min / max", lxy=(1013, 335))
    arrow(s, (1845, y1), (1845, 300), (1780, 300), (1780, 225), label="draft MO / RFQ", lxy=(1853, 335))
    s.add(f'<path d="M1845,{y1 + h} L1845,{y1 + h + 30} L1545,{y1 + h + 30} L1545,{y1 + h + 4}" fill="none" '
          f'stroke="{AI_LINE}" stroke-width="1.4" stroke-dasharray="5,4" marker-end="url(#seq)"/>')
    s.text(1720, y1 + h + 46, "tool result goes back to the agent (loop)", 11, anchor="start", fill=AI_LINE)


def _event_row(s: Svg, y2: float, h: float) -> None:
    s.text(120, y2 - 16, "Between runs (events)", 13, anchor="start", weight="bold", fill=MUTED)
    ev = [(1960, 300, "Read changes from Odoo;\neach event processed once", "rule"),
          (1610, 290, "Division rule (formula):\nshortage, spike, capacity,\nbudget, room, receipt, match", "rule"),
          (1250, 270, "Exception case with\nevidence and owner role", "rule"),
          (900, 280, "AI 3: Gemini explainer\nwrites a note that ends\nwith its sources", "ai"),
          (340, 300, "After approval: re-read Odoo;\nqty bound to the approval;\ncreate one draft RFQ", "rule")]
    for x, w, lab, kind in ev:
        box(s, x, y2, w, h, lab, kind)
    arrow(s, (2125, 225), (2125, y2), label="read", lxy=(2133, 335))
    for (x, _, _, _), (nx, nw, _, _) in zip(ev[:3], ev[1:4]):
        arrow(s, (x, y2 + h / 2), (nx + nw, y2 + h / 2))
    arrow(s, (490, y2), (490, 620), (1700, 620), (1700, 225), label="draft RFQ", lxy=(1708, 600))


def _people_row(s: Svg, y1: float, y2: float, h: float) -> None:
    yp = 945
    box(s, 900, yp, 300, 76, "Owning manager decides the case\n(Odoo login; role from Odoo)", "human")
    box(s, 340, yp, 300, 76, "Planner confirms MOs; buyer sends\nRFQ; manager approves PO in Odoo", "human")
    box(s, 1300, yp, 300, 76, "Planner reviews a big parameter\njump (> 60%) before it applies", "human")
    arrow(s, (1040, y2 + h), (1040, yp), label="advice only", lxy=(1048, 830))
    arrow(s, (900, yp + 38), (700, yp + 38), (700, 820), (640, 820), (640, y2 + h), label="approve", lxy=(708, 860))
    arrow(s, (1265, y1 + h), (1265, 580), (1575, 580), (1575, yp), label="PARAM_JUMP case", lxy=(1583, 860), dash=True)
    s.add(f'<polyline points="340,{yp + 38} 95,{yp + 38} 95,190 120,190" fill="none" stroke="{HUMAN_LINE}" '
          f'stroke-width="1.7" stroke-dasharray="6,4" marker-end="url(#seq)"/>')
    s.text(103, 925, "people confirm the drafts in Odoo", 11, anchor="start", fill=HUMAN_LINE)


def _ai_table(s: Svg, ty: float) -> None:
    s.add(f'<rect x="40" y="{ty}" width="2320" height="190" fill="white" stroke="{AI_LINE}" stroke-width="1.5" rx="8"/>')
    s.text(60, ty + 22, "Where the AI decides, and where it may not", 14, anchor="start", weight="bold", fill=AI_LINE)
    rows = [("AI 1  Prophet (machine learning)", "which forecast model fits best (MAPE on the last 6 months)",
             "set a quantity; a model above 25% MAPE is not used and the last parameters stay"),
            ("AI 2  LangGraph agent + Gemini", "which tool to call next, for which product code",
             "choose a quantity (it comes from the plan), confirm, approve, post or pay; other tool names are refused"),
            ("AI 3  Gemini explainer", "the wording of the note to the manager, with its sources",
             "change a number or a case state; the note is stored as advice only"),
            ("Formulas and rules (no AI)", "every quantity: SS, ROP, Target, order qty, shortage, budget, match", "")]
    for x, head in ((80, "Component"), (470, "Decides"), (1130, "May not")):
        s.text(x, ty + 52, head, 12, anchor="start", weight="bold")
    for i, (a, b, c) in enumerate(rows):
        y = ty + 80 + 26 * i
        s.text(80, y, a, 12, anchor="start", weight="bold", fill=AI_LINE if i < 3 else NAVY)
        s.text(470, y, b, 12, anchor="start")
        s.text(1130, y, c, 12, anchor="start")
    for i, (kind, text) in enumerate([("ai", "AI component"), ("rule", "deterministic code"),
                                      ("human", "person decides"), ("odoo", "data in Odoo")]):
        x, y = 1960 + (i % 2) * 190, ty + 52 + (i // 2) * 34
        fill, line = KIND_STYLE[kind]
        s.add(f'<rect x="{x}" y="{y - 10}" width="26" height="20" rx="4" fill="{fill}" stroke="{line}" stroke-width="1.8"/>')
        s.text(x + 34, y, text, 12, anchor="start")


def ai_position() -> str:
    s = Svg(2400, 1300)
    y1, y2, h = 370, 660, 96
    _bands(s)
    _monthly_row(s, y1, h)
    _event_row(s, y2, h)
    _people_row(s, y1, y2, h)
    _ai_table(s, 1070)
    return s.render("Where AI sits in the Aerobike planning flow",
                    "Three AI parts (purple); every quantity comes from formulas; nothing crosses the gateway "
                    "except reads, min / max and drafts; people approve.")


def main() -> None:
    out = Path(__file__).resolve().parent
    (out / "ERD.svg").write_text(erd(), encoding="utf-8")
    (out / "AI_position.svg").write_text(ai_position(), encoding="utf-8")
    print("wrote ERD.svg and AI_position.svg in", out)


if __name__ == "__main__":
    main()
