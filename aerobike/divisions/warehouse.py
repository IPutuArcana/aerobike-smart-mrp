"""Warehouse division: goods receipt check and hand-off to Procurement.

Every supplier receipt this month (done stock.move linked to a PO line) is
compared with the PO line. If the warehouse received more than 2% less than
ordered, a SHORT_RECEIPT case opens for the Warehouse Manager, and Procurement
re-checks the item at once WITHOUT counting the missing quantity as incoming
(the supplier did not deliver it, so it is not trusted supply). If that re-check
shows a shortage, a SUPPLIER_SHORTAGE case opens for the Procurement Manager,
which then follows the normal approval and emergency RFQ path.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from aerobike.config import RECEIPT_QTY_TOLERANCE
from aerobike.divisions import code_of
from aerobike.divisions.finance import month_start, received_qty
from aerobike.exceptions.cases import open_case
from aerobike.exceptions.events import current_supply, latest_plan
from aerobike.exceptions.rules import check_supply_shortage
from aerobike.governance.store import Store, utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.inventory import OK

ACTOR = "aerobike.bot"


def detect_receipts(gw: OdooGateway, store: Store, as_of: datetime) -> list[dict[str, Any]]:
    moves = gw.search_read("stock.move", [["state", "=", "done"], ["location_usage", "=", "supplier"],
                                          ["date", ">=", month_start(as_of)]],
                           ["product_id", "quantity", "purchase_line_id", "date"])
    seen = {r["event_id"] for r in store.rows("SELECT event_id FROM processed_event "
                                              "WHERE event_id LIKE 'RCV-%'")}
    return [{"event_id": f"RCV-{m['id']}", "type": "GOODS_RECEIVED", "move_id": m["id"],
             "po_line_id": m2o_id(m["purchase_line_id"]), "product_code": code_of(m["product_id"]),
             "qty": float(m["quantity"]), "date": m["date"]}
            for m in moves if m2o_id(m.get("purchase_line_id")) and f"RCV-{m['id']}" not in seen]


def procurement_recheck(gw: OdooGateway, store: Store, code: str, as_of: datetime,
                        exclude_line: int | None = None) -> dict[str, Any] | None:
    """Shortage rule with fresh Odoo data, ignoring the open rest of one PO line."""
    plan, supply = latest_plan(store, code), current_supply(gw, code)
    if plan is None or supply is None or supply["seller"] is None:
        return None
    lead = max(float(plan["lead_days"]), float(supply["seller"]["delay"]))
    d, ss = plan["monthly_demand"] / 30.0, plan["safety_stock"]
    incoming = [(q, t) for q, t, lid in supply["incoming"] if lid != exclude_line]
    check = check_supply_shortage(supply["on_hand"], supply["reserved"], incoming, as_of, d, lead, ss)
    return {"run_id": plan["run_id"], "d": round(d, 2), "lead_days_new": lead, "safety_stock": ss,
            "on_hand": supply["on_hand"], "available": check.available, "required": check.required,
            "shortage": check.shortage, "severity": check.severity, "excluded_po_line": exclude_line,
            "stock_read_at": supply["read_at"]}


def handle_receipt(gw: OdooGateway, store: Store, event: dict[str, Any], as_of: datetime,
                   tolerance: float = RECEIPT_QTY_TOLERANCE) -> dict[str, Any]:
    code, line_id = event["product_code"], event["po_line_id"]
    with store.transaction() as conn:
        try:
            conn.execute("INSERT INTO processed_event VALUES (?,?)", (event["event_id"], utc_now()))
        except sqlite3.IntegrityError:
            store.audit(ACTOR, "DUPLICATE_EVENT_IGNORED", {"event_id": event["event_id"]})
            return {"outcome": "DUPLICATE_IGNORED", "case_id": None}
        store.audit(ACTOR, "EVENT_RECEIVED", event)
        pol = gw.read("purchase.order.line", "read", [line_id], fields=["product_qty", "order_id"])[0]
        ordered, received = float(pol["product_qty"]), received_qty(gw, line_id)
        missing = round(ordered - received, 2)
        facts = {"po_id": m2o_id(pol["order_id"]), "po_line": line_id, "ordered": ordered,
                 "received": received, "missing": missing}
        if missing <= ordered * tolerance:
            store.audit(ACTOR, "RECEIPT_OK", {"event_id": event["event_id"], **facts})
            return {"outcome": "RECEIPT_OK", "case_id": None, **facts}
        recheck = procurement_recheck(gw, store, code, as_of, exclude_line=line_id)
        short = recheck is not None and recheck["severity"] != OK
        case_id, _ = open_case(store, f"RECEIPT:{event['move_id']}", "SHORT_RECEIPT", code,
                               "Critical" if short else "Warning", "READY_FOR_REVIEW", missing,
                               {"event": event, **facts, "procurement_recheck": recheck,
                                "ask": "accept the partial delivery (backorder stays open) "
                                       "or reject it (supplier must re-deliver)"}, ACTOR)
        supply_case = None
        if short:
            supply_case, _ = open_case(store, f"SUPPLY:{code}:{as_of:%Y-%m-%d}", "SUPPLIER_SHORTAGE",
                                       code, recheck["severity"], "READY_FOR_REVIEW", recheck["shortage"],
                                       {"event": event, **recheck, "from_case": case_id}, ACTOR)
    return {"outcome": "CASE_OPENED", "case_id": case_id, "supply_case": supply_case,
            "recheck": recheck, **facts}
