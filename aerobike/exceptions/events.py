"""Event-to-response flow (Week 11/12) for supplier delivery changes.

detect_po_changes  polls open purchase lines and emits SUPPLIER_DATE_CHANGED
                   when date_planned differs from the last snapshot
handle_event       idempotent: one event id is processed once; re-reads current
                   stock (not a cache), applies the shortage rule, opens a case
                   READY_FOR_REVIEW (or NEEDS_VERIFICATION if data is missing),
                   then asks the LLM for an explanation. The LLM is advice only:
                   if it fails the case still exists and AI_UNAVAILABLE is logged.
execute_approved   after a Procurement Manager approves: re-check with fresh
                   data, then create ONE draft RFQ through the gateway, or close
                   the case if the shortage is gone, or stop at the value limit.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from datetime import datetime
from typing import Any, Callable

from aerobike.config import APPROVAL_QTY_TOLERANCE, ORIGIN_PREFIX, RFQ_VALUE_LIMIT_TWD
from aerobike.divisions import finance
from aerobike.divisions.production import affected_work
from aerobike.divisions.storage import storage_notice
from aerobike.exceptions.cases import get_case, open_case, transition
from aerobike.exceptions.rules import check_supply_shortage
from aerobike.governance.store import Store, utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.inventory import OK
from aerobike.planning.ingest import parse

log = logging.getLogger(__name__)
ACTOR = "aerobike.bot"
Explainer = Callable[[dict[str, Any]], str]


def _product(gw: OdooGateway, code: str) -> dict[str, Any] | None:
    rows = gw.search_read("product.product", [["default_code", "=", code]],
                          ["default_code", "product_tmpl_id"], limit=1)
    return rows[0] if rows else None


def detect_po_changes(gw: OdooGateway, store: Store) -> list[dict[str, Any]]:
    pos = gw.search_read("purchase.order", [["state", "=", "purchase"]], ["id"])
    lines = gw.search_read("purchase.order.line", [["order_id", "in", [p["id"] for p in pos]]],
                           ["product_id", "date_planned", "product_qty", "order_id"])
    events = []
    for line in lines:
        snap = store.one("SELECT date_planned FROM po_snapshot WHERE po_line_id=?", (line["id"],))
        store.conn.execute("INSERT INTO po_snapshot VALUES (?,?,?) ON CONFLICT(po_line_id) DO UPDATE "
                           "SET date_planned=excluded.date_planned, product_qty=excluded.product_qty",
                           (line["id"], line["date_planned"], line["product_qty"]))
        if snap and snap["date_planned"] != line["date_planned"]:
            code = line["product_id"][1].split("]")[0].lstrip("[") if line["product_id"] else ""
            events.append({"event_id": f"POL-{line['id']}@{line['date_planned']}",
                           "type": "SUPPLIER_DATE_CHANGED", "po_line_id": line["id"],
                           "po_id": m2o_id(line["order_id"]), "product_code": code,
                           "old": snap["date_planned"], "new": line["date_planned"]})
    return events


def current_supply(gw: OdooGateway, code: str) -> dict[str, Any] | None:
    """Fresh read of stock, open incoming and supplier lead time for one product."""
    prod = _product(gw, code)
    if prod is None:
        return None
    wh = gw.search_read("stock.warehouse", [], ["lot_stock_id"], limit=1)
    quants = gw.search_read("stock.quant", [["product_id", "=", prod["id"]],
                                            ["location_id", "=", m2o_id(wh[0]["lot_stock_id"])]],
                            ["quantity", "reserved_quantity"])
    pos = [p["id"] for p in gw.search_read("purchase.order", [["state", "=", "purchase"]], ["id"])]
    lines = gw.search_read("purchase.order.line", [["order_id", "in", pos],
                                                   ["product_id", "=", prod["id"]]],
                           ["product_qty", "date_planned", "order_id"])
    receipts = gw.search_read("stock.move", [["state", "=", "done"], ["product_id", "=", prod["id"]],
                                             ["location_usage", "=", "supplier"]],
                              ["purchase_line_id", "quantity"])
    got: dict[int, float] = {}
    for mv in receipts:
        lid = m2o_id(mv.get("purchase_line_id"))
        if lid:
            got[lid] = got.get(lid, 0.0) + float(mv["quantity"])
    incoming = [(float(l["product_qty"]) - got.get(l["id"], 0.0), parse(l["date_planned"]), l["id"])
                for l in lines if float(l["product_qty"]) - got.get(l["id"], 0.0) > 0]
    sellers = gw.search_read("product.supplierinfo",
                             [["product_tmpl_id", "=", m2o_id(prod["product_tmpl_id"])]],
                             ["partner_id", "delay", "min_qty", "price"], limit=1)
    return {"product_id": prod["id"], "has_quant": bool(quants),
            "on_hand": sum(float(q["quantity"]) for q in quants),
            "reserved": sum(float(q["reserved_quantity"] or 0) for q in quants),
            "incoming": incoming, "seller": sellers[0] if sellers else None,
            "read_at": utc_now()}


def latest_plan(store: Store, code: str) -> dict[str, Any] | None:
    return store.one("SELECT i.* FROM item_plan i JOIN plan_run r ON r.run_id=i.run_id "
                     "WHERE i.code=? AND r.status='DONE' ORDER BY r.created_at DESC LIMIT 1", (code,))


def handle_event(gw: OdooGateway, store: Store, event: dict[str, Any], as_of: datetime,
                 explainer: Explainer | None = None) -> dict[str, Any]:
    code = event["product_code"]
    with store.transaction() as conn:
        try:
            conn.execute("INSERT INTO processed_event VALUES (?,?)", (event["event_id"], utc_now()))
        except sqlite3.IntegrityError:
            store.audit(ACTOR, "DUPLICATE_EVENT_IGNORED", {"event_id": event["event_id"]})
            return {"outcome": "DUPLICATE_IGNORED", "case_id": None}
        store.audit(ACTOR, "EVENT_RECEIVED", event)
        plan, supply = latest_plan(store, code), current_supply(gw, code)
        key = f"SUPPLY:{code}:{as_of:%Y-%m-%d}"
        if plan is None or supply is None or not supply["has_quant"] or supply["seller"] is None:
            reason = ("no planning parameters" if plan is None else
                      "stock record missing: stock is unknown, not zero")
            case_id, _ = open_case(store, key, "SUPPLIER_SHORTAGE", code, "Warning",
                                   "NEEDS_VERIFICATION", 0.0, {"event": event, "reason": reason}, ACTOR)
            return {"outcome": "NEEDS_VERIFICATION", "case_id": case_id}
        lead_new = max(float(plan["lead_days"]), float(supply["seller"]["delay"]))
        d, ss = plan["monthly_demand"] / 30.0, plan["safety_stock"]
        check = check_supply_shortage(supply["on_hand"], supply["reserved"],
                                      [(q, t) for q, t, _ in supply["incoming"]], as_of, d, lead_new, ss)
        evidence = {"event": event, "run_id": plan["run_id"], "d": round(d, 2),
                    "lead_days_new": lead_new, "safety_stock": ss, "on_hand": supply["on_hand"],
                    "reserved": supply["reserved"], "incoming_lines": [lid for *_, lid in supply["incoming"]],
                    "available": check.available, "required": check.required,
                    "shortage": check.shortage, "excluded_incoming": check.excluded_incoming,
                    "stock_read_at": supply["read_at"],
                    "affected_work": affected_work(gw, code)}      # Production impact
        if check.severity == OK:
            store.audit(ACTOR, "CHECK_OK", evidence)
            return {"outcome": "CHECK_OK", "case_id": None, "check": check}
        case_id, _ = open_case(store, key, "SUPPLIER_SHORTAGE", code, check.severity,
                               "READY_FOR_REVIEW", check.shortage, evidence, ACTOR)
    _add_ai_note(store, case_id, evidence, explainer)
    return {"outcome": "CASE_OPENED", "case_id": case_id, "check": check}


def _add_ai_note(store: Store, case_id: int, evidence: dict[str, Any],
                 explainer: Explainer | None) -> None:
    if explainer is None:
        return
    try:
        note = explainer(evidence)
    except Exception as exc:          # advice is optional; never lose the case
        store.audit(ACTOR, "AI_UNAVAILABLE", {"error": type(exc).__name__}, case_id)
        return
    store.conn.execute("UPDATE exception_case SET ai_note=? WHERE id=?", (note, case_id))
    store.audit(ACTOR, "AI_NOTE_ADDED", {"chars": len(note), "grounded_on": sorted(evidence)}, case_id)


def rfq_qty(shortage: float, seller: dict[str, Any]) -> float:
    """Units to order for a shortage: whole units, at least the supplier minimum."""
    return float(max(math.ceil(shortage), math.ceil(seller["min_qty"] or 1)))


def _withdraw_approval(store: Store, case_id: int, new_shortage: float,
                       approved_qty: float, new_qty: float) -> dict[str, Any]:
    """The re-check needs a different quantity than the manager approved.

    An approval covers one specific action (Week 14): if the quantity changed,
    the approval is withdrawn and a human must look again. The case keeps the
    new shortage so the next approval is for the new number.
    """
    note = (f"approval covered {approved_qty:g} units; re-check needs {new_qty:g}; "
            "approval withdrawn, re-approval required")
    with store.transaction() as conn:
        conn.execute("UPDATE exception_case SET shortage_qty=? WHERE id=?", (new_shortage, case_id))
        transition(store, case_id, "NEEDS_VERIFICATION", ACTOR, note,
                   extra={"approved_qty": approved_qty, "new_qty": new_qty})
    return {"outcome": "QTY_CHANGED", "approved_qty": approved_qty, "new_qty": new_qty}


def execute_approved(gw: OdooGateway, store: Store, case_id: int, as_of: datetime) -> dict[str, Any]:
    case = get_case(store, case_id)
    if case["status"] != "APPROVED":
        raise PermissionError(f"case {case_id} is {case['status']}; only APPROVED cases are executed")
    ev = json.loads(case["evidence_json"])
    supply = current_supply(gw, case["product_code"])          # stale-context control
    check = check_supply_shortage(supply["on_hand"], supply["reserved"],
                                  [(q, t) for q, t, _ in supply["incoming"]], as_of,
                                  ev["d"], ev["lead_days_new"], ev["safety_stock"])
    if check.shortage <= 0:
        transition(store, case_id, "CLOSED_NO_ACTION", ACTOR, "recheck: shortage no longer exists")
        return {"outcome": "CLOSED_NO_ACTION"}
    seller = supply["seller"]
    needed = rfq_qty(check.shortage, seller)
    qty = rfq_qty(case["shortage_qty"], seller)                # approval is bound to this qty
    if abs(needed - qty) > APPROVAL_QTY_TOLERANCE * qty:
        return _withdraw_approval(store, case_id, check.shortage, qty, needed)
    value = qty * float(seller["price"] or 0)
    if value > RFQ_VALUE_LIMIT_TWD:
        transition(store, case_id, "NEEDS_VERIFICATION", ACTOR,
                   f"value {value:,.0f} TWD above limit {RFQ_VALUE_LIMIT_TWD:,} TWD")
        return {"outcome": "VALUE_LIMIT", "value": value}
    gate = finance.budget_gate(gw, store, case, value, as_of)     # Finance: second key
    if gate is not None:
        return gate
    origin = f"{ORIGIN_PREFIX}-CASE-{case_id}"
    with store.transaction() as conn:
        po_id = gw.create_draft("purchase.order", {
            "partner_id": m2o_id(seller["partner_id"]), "origin": origin,
            "order_line": [(0, 0, {"product_id": supply["product_id"], "product_qty": qty,
                                   "price_unit": seller["price"]})]})
        conn.execute("INSERT INTO draft_order(run_id, code, odoo_model, odoo_id, qty, value_twd, "
                     "source, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (ev["run_id"], case["product_code"], "purchase.order", po_id, qty, value,
                      f"case:{case_id}", case["decided_by"] or ACTOR, utc_now()))
        finance.close_budget_case(store, case, po_id)
        transition(store, case_id, "RECORDED", ACTOR, f"draft RFQ {po_id} created for {qty:g}",
                   extra={"odoo_purchase_order": po_id, "qty": qty, "value_twd": value})
        storage_case = storage_notice(store, case["product_code"], supply, qty, case_id)  # Warehouse
    return {"outcome": "RECORDED", "purchase_order": po_id, "qty": qty, "value": value,
            "storage_case": storage_case}
