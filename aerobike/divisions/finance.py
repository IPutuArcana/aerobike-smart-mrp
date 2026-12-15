"""Finance division: purchasing budget (second key), 3-way match, inventory value.

Budget (two-key approval)
    committed = open draft RFQs from this system + POs confirmed this month
    A planning draft that would push committed spend over the monthly budget is
    not created: it becomes a BUDGET_OVERRUN case. An emergency RFQ approved by
    the Procurement Manager also needs the Finance Manager when it breaks the
    budget: execute_approved waits until Finance approves (or rejects).

3-way match (PO, receipt, vendor bill)
    Every draft vendor bill line is matched against its PO line and what the
    warehouse actually received. Billed more than received, billed more than
    ordered, or price more than 2% off the PO -> MATCH_EXCEPTION for Finance.
    The bot never posts or pays a bill; Finance does that in Odoo.

Inventory value
    on hand x standard cost, the cash tied up in stock (KPI).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aerobike.config import MONTHLY_PURCHASE_BUDGET_TWD, ORIGIN_PREFIX, PRICE_VARIANCE_LIMIT
from aerobike.divisions import code_of
from aerobike.exceptions.cases import open_case, transition
from aerobike.governance.store import Store, utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.ingest import read_items, read_stock

ACTOR = "aerobike.bot"
EPS = 1e-9


# ---------------- budget ----------------
def month_start(as_of: datetime) -> str:
    return f"{as_of:%Y-%m}-01 00:00:00"


def committed_spend(gw: OdooGateway, as_of: datetime) -> dict[str, Any]:
    drafts = gw.search_read("purchase.order", [["state", "=", "draft"],
                                               ["origin", "ilike", ORIGIN_PREFIX]], ["id"])
    confirmed = gw.search_read("purchase.order", [["state", "in", ["purchase", "done"]],
                                                  ["date_approve", ">=", month_start(as_of)]], ["id"])
    ids = [p["id"] for p in drafts + confirmed]
    lines = gw.search_read("purchase.order.line", [["order_id", "in", ids]],
                           ["product_qty", "price_unit"]) if ids else []
    total = sum(float(l["product_qty"]) * float(l["price_unit"]) for l in lines)
    return {"total": round(total, 2), "draft_po_ids": [p["id"] for p in drafts],
            "confirmed_po_ids": [p["id"] for p in confirmed]}


def within_budget(gw: OdooGateway, value: float, as_of: datetime,
                  budget: float = MONTHLY_PURCHASE_BUDGET_TWD) -> tuple[bool, dict[str, Any]]:
    spend = committed_spend(gw, as_of)
    return spend["total"] + value <= budget, {**spend, "new_value": round(value, 2), "budget": budget}


def _budget_key(case: dict[str, Any]) -> str:
    return f"BUDGET:CASE-{case['id']}:v{case['version']}"


def budget_gate(gw: OdooGateway, store: Store, case: dict[str, Any], value: float,
                as_of: datetime, budget: float = MONTHLY_PURCHASE_BUDGET_TWD) -> dict[str, Any] | None:
    """None = go ahead. Otherwise the outcome that stops the purchase for now."""
    existing = store.one("SELECT id, status FROM exception_case WHERE case_key=?", (_budget_key(case),))
    if existing:
        if existing["status"] == "APPROVED":
            return None
        if existing["status"] == "REJECTED":
            transition(store, existing["id"], "RECORDED", ACTOR, "finance rejected; no purchase made")
            transition(store, case["id"], "NEEDS_VERIFICATION", ACTOR,
                       f"finance rejected the budget overrun (case {existing['id']})")
            return {"outcome": "FINANCE_REJECTED", "budget_case": existing["id"]}
        return {"outcome": "WAITING_FINANCE", "budget_case": existing["id"]}
    ok, spend = within_budget(gw, value, as_of, budget)
    if ok:
        return None
    over = round(spend["total"] + value - budget, 2)
    case_id, _ = open_case(store, _budget_key(case), "BUDGET_OVERRUN", case["product_code"], "Warning",
                           "READY_FOR_REVIEW", 0.0,
                           {**spend, "over_by": over, "from_case": case["id"],
                            "ask": "approve the extra spend or reject it"}, ACTOR)
    return {"outcome": "WAITING_FINANCE", "budget_case": case_id, "over_by": over}


def close_budget_case(store: Store, case: dict[str, Any], po_id: int) -> None:
    row = store.one("SELECT id, status FROM exception_case WHERE case_key=?", (_budget_key(case),))
    if row and row["status"] == "APPROVED":
        transition(store, row["id"], "RECORDED", ACTOR, f"draft RFQ {po_id} created",
                   extra={"purchase_order": po_id})


# ---------------- 3-way match ----------------
@dataclass(frozen=True)
class MatchResult:
    ordered: float
    received: float
    billed: float
    po_price: float
    bill_price: float
    issues: tuple[str, ...]


def three_way_match(ordered: float, received: float, billed: float, po_price: float,
                    bill_price: float, price_tol: float = PRICE_VARIANCE_LIMIT) -> MatchResult:
    if min(ordered, received, billed, po_price, bill_price) < 0:
        raise ValueError("quantities and prices must be >= 0")
    issues = []
    if billed > received + EPS:
        issues.append(f"billed {billed:g} but received {received:g}")
    if billed > ordered + EPS:
        issues.append(f"billed {billed:g} but ordered {ordered:g}")
    if po_price > 0 and abs(bill_price - po_price) / po_price > price_tol + EPS:
        issues.append(f"price {bill_price:g} vs PO {po_price:g} "
                      f"({(bill_price - po_price) / po_price:+.1%})")
    return MatchResult(ordered, received, billed, po_price, bill_price, tuple(issues))


def received_qty(gw: OdooGateway, po_line_id: int) -> float:
    moves = gw.search_read("stock.move", [["state", "=", "done"],
                                          ["purchase_line_id", "=", po_line_id]], ["quantity"])
    return sum(float(m["quantity"]) for m in moves)


def detect_bills(gw: OdooGateway, store: Store) -> list[dict[str, Any]]:
    bills = gw.search_read("account.move", [["move_type", "=", "in_invoice"], ["state", "=", "draft"]],
                           ["partner_id", "ref"])
    seen = {r["event_id"] for r in store.rows("SELECT event_id FROM processed_event "
                                              "WHERE event_id LIKE 'BILL-%'")}
    return [{"event_id": f"BILL-{b['id']}", "type": "VENDOR_BILL", "bill_id": b["id"],
             "supplier": b["partner_id"][1] if b.get("partner_id") else "", "ref": b.get("ref") or ""}
            for b in bills if f"BILL-{b['id']}" not in seen]


def _match_lines(gw: OdooGateway, bill_id: int) -> list[dict[str, Any]]:
    lines = gw.search_read("account.move.line", [["move_id", "=", bill_id]],
                           ["product_id", "quantity", "price_unit", "purchase_line_id"])
    out = []
    for l in [l for l in lines if l.get("product_id")]:
        code, pol_id = code_of(l["product_id"]), m2o_id(l.get("purchase_line_id"))
        if not pol_id:
            out.append({"product": code, "bill_line": l["id"],
                        "issues": ["no purchase order line: cannot match"]})
            continue
        pol = gw.read("purchase.order.line", "read", [pol_id],
                      fields=["product_qty", "price_unit", "order_id"])[0]
        m = three_way_match(float(pol["product_qty"]), received_qty(gw, pol_id), float(l["quantity"]),
                            float(pol["price_unit"]), float(l["price_unit"]))
        out.append({"product": code, "bill_line": l["id"], "po_id": m2o_id(pol["order_id"]),
                    "po_line": pol_id, "ordered": m.ordered, "received": m.received,
                    "billed": m.billed, "po_price": m.po_price, "bill_price": m.bill_price,
                    "issues": list(m.issues)})
    return out


def handle_bill(gw: OdooGateway, store: Store, event: dict[str, Any]) -> dict[str, Any]:
    with store.transaction() as conn:
        try:
            conn.execute("INSERT INTO processed_event VALUES (?,?)", (event["event_id"], utc_now()))
        except sqlite3.IntegrityError:
            store.audit(ACTOR, "DUPLICATE_EVENT_IGNORED", {"event_id": event["event_id"]})
            return {"outcome": "DUPLICATE_IGNORED", "case_id": None}
        store.audit(ACTOR, "EVENT_RECEIVED", event)
        lines = _match_lines(gw, event["bill_id"])
        bad = [l for l in lines if l["issues"]]
        if not bad:
            store.audit(ACTOR, "MATCH_OK", {"bill_id": event["bill_id"], "lines": len(lines)})
            return {"outcome": "MATCH_OK", "case_id": None, "lines": lines}
        over_billed = sum(max(0.0, l.get("billed", 0) - l.get("received", 0)) for l in bad)
        case_id, _ = open_case(store, f"MATCH:BILL-{event['bill_id']}", "MATCH_EXCEPTION",
                               bad[0]["product"], "Warning", "READY_FOR_REVIEW", over_billed,
                               {"event": event, "lines": lines,
                                "ask": "hold payment until the supplier corrects the bill"}, ACTOR)
    return {"outcome": "CASE_OPENED", "case_id": case_id, "lines": lines}


# ---------------- KPI ----------------
def inventory_value(gw: OdooGateway) -> dict[str, float]:
    items, _ = read_items(gw)
    stock, _ = read_stock(gw, items)
    by_item = {c: round(on * items[c].cost, 2) for c, (on, _) in stock.items() if c in items}
    return {"total": round(sum(by_item.values()), 2), **by_item}
