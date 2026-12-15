"""Week 10-12 event-to-response workflow: the five-case matrix and HITL controls.

Scenario: Brandon's lithium-cell delay on the seeded Aerobike data. The open
cell PO (12,600 units) is pushed to 2027-01-15 and supplier lead time goes 30 -> 40.
"""

from __future__ import annotations

import json

import pytest

from aerobike.exceptions import events as ev_mod
from aerobike.exceptions.cases import ConflictError, InvalidTransition, decide, get_case, transition
from aerobike.exceptions.events import current_supply, detect_po_changes, execute_approved, handle_event
from aerobike.odoo import m2o_id
from tests.conftest import events

CELL = "LI-CELL-21700"


def _delay(odoo, gw, new_date="2027-01-15 09:00:00", new_delay=40):
    supply = current_supply(gw, CELL)
    _, _, line_id = max(supply["incoming"], key=lambda x: x[0])
    odoo.execute("purchase.order.line", "write", [line_id], {"date_planned": new_date})
    odoo.execute("product.supplierinfo", "write", [supply["seller"]["id"]], {"delay": new_delay})


def _set_stock(odoo, gw, qty):
    pid = current_supply(gw, CELL)["product_id"]
    qid = odoo.execute("stock.quant", "search", [["product_id", "=", pid]])[0]
    odoo.execute("stock.quant", "write", [qid], {"quantity": qty})


@pytest.fixture
def event(plan, gw, store, odoo):
    detect_po_changes(gw, store)            # baseline snapshot of open PO dates
    _delay(odoo, gw)
    found = detect_po_changes(gw, store)
    assert len(found) == 1
    return found[0]


@pytest.fixture
def case_id(event, gw, store, plan):
    return handle_event(gw, store, event, plan.snapshot.as_of)["case_id"]


# 1 Normal: nothing changed -> no event, no case
def test_normal_no_change_no_alert(plan, gw, store):
    detect_po_changes(gw, store)
    assert detect_po_changes(gw, store) == []
    assert store.one("SELECT COUNT(*) n FROM exception_case WHERE kind='SUPPLIER_SHORTAGE'")["n"] == 0


def test_normal_change_inside_window_is_check_ok(plan, gw, store, odoo):
    detect_po_changes(gw, store)
    _delay(odoo, gw, new_date="2026-12-05 09:00:00", new_delay=30)
    out = handle_event(gw, store, detect_po_changes(gw, store)[0], plan.snapshot.as_of)
    assert out["outcome"] == "CHECK_OK" and out["case_id"] is None


# 2 Exception: the delay is detected with the right numbers and evidence
def test_exception_detected(event, gw, store, plan):
    out = handle_event(gw, store, event, plan.snapshot.as_of)
    case = get_case(store, out["case_id"])
    evidence = json.loads(case["evidence_json"])
    assert out["outcome"] == "CASE_OPENED" and case["status"] == "READY_FOR_REVIEW"
    assert case["severity"] == "Critical" and evidence["excluded_incoming"] == 12600
    assert evidence["lead_days_new"] == 40 and evidence["run_id"] == plan.run_id
    assert case["shortage_qty"] == pytest.approx(evidence["required"] - evidence["available"])


# 3 Boundary: available == required is not an exception; one unit less is
def test_boundary_equal_and_minus_one(event, gw, store, plan, odoo):
    first = handle_event(gw, store, event, plan.snapshot.as_of)["check"]
    _set_stock(odoo, gw, first.required)
    again = dict(event, event_id=event["event_id"] + "#eq")
    assert handle_event(gw, store, again, plan.snapshot.as_of)["outcome"] == "CHECK_OK"
    _set_stock(odoo, gw, first.required - 1)
    minus = handle_event(gw, store, dict(event, event_id=event["event_id"] + "#m1"),
                         plan.snapshot.as_of)["check"]
    assert minus.shortage == pytest.approx(1) and minus.severity == "Warning"


# 4 Duplicate: replaying the same event has no second business effect
def test_duplicate_event_ignored(event, gw, store, plan):
    handle_event(gw, store, event, plan.snapshot.as_of)
    out = handle_event(gw, store, event, plan.snapshot.as_of)
    assert out["outcome"] == "DUPLICATE_IGNORED"
    assert store.one("SELECT COUNT(*) n FROM exception_case WHERE kind='SUPPLIER_SHORTAGE'")["n"] == 1
    assert events(store, "DUPLICATE_EVENT_IGNORED")


# 5 Failure / authorization
def test_missing_stock_goes_to_verification(event, gw, store, plan, odoo):
    pid = current_supply(gw, CELL)["product_id"]
    odoo.execute("stock.quant", "unlink", odoo.execute("stock.quant", "search", [["product_id", "=", pid]]))
    out = handle_event(gw, store, event, plan.snapshot.as_of)
    assert out["outcome"] == "NEEDS_VERIFICATION"
    assert "unknown, not zero" in get_case(store, out["case_id"])["evidence_json"]


def test_ai_down_keeps_case(event, gw, store, plan):
    def broken(_):
        raise ConnectionError("gemini timeout")

    out = handle_event(gw, store, event, plan.snapshot.as_of, explainer=broken)
    assert get_case(store, out["case_id"])["status"] == "READY_FOR_REVIEW"
    assert events(store, "AI_UNAVAILABLE")


def test_ai_note_is_stored_as_advice(event, gw, store, plan):
    out = handle_event(gw, store, event, plan.snapshot.as_of, explainer=lambda e: "Cells are late.")
    case = get_case(store, out["case_id"])
    assert case["ai_note"] == "Cells are late." and case["status"] == "READY_FOR_REVIEW"


def test_unauthorized_user_cannot_approve(case_id, store):
    with pytest.raises(PermissionError):
        decide(store, case_id, "lin.buyer", "approve")
    with pytest.raises(PermissionError):
        decide(store, case_id, "intruder", "approve")
    assert get_case(store, case_id)["status"] == "READY_FOR_REVIEW"
    assert len(events(store, "UNAUTHORIZED_ATTEMPT")) == 2


def test_concurrent_decisions_second_one_loses(case_id, store):
    decide(store, case_id, "chen.manager", "approve", expected_version=1)
    with pytest.raises(ConflictError):
        decide(store, case_id, "chen.manager", "request_info", expected_version=1)
    assert get_case(store, case_id)["status"] == "APPROVED"


def test_illegal_transition_blocked(case_id, store):
    with pytest.raises(InvalidTransition):
        transition(store, case_id, "RECORDED", "aerobike.bot")
    assert events(store, "ILLEGAL_TRANSITION")
    with pytest.raises(ValueError):
        decide(store, case_id, "chen.manager", "auto_approve")


# Controlled action after approval
def test_execute_only_after_approval_then_once(case_id, gw, store, plan, odoo):
    with pytest.raises(PermissionError):
        execute_approved(gw, store, case_id, plan.snapshot.as_of)
    decide(store, case_id, "chen.manager", "approve", "ok")
    out = execute_approved(gw, store, case_id, plan.snapshot.as_of)
    po = odoo.execute("purchase.order", "read", [out["purchase_order"]], fields=["state", "origin"])[0]
    assert out["outcome"] == "RECORDED" and po["state"] == "draft"
    assert po["origin"] == f"AEROBIKE-PLAN-CASE-{case_id}"
    assert get_case(store, case_id)["decided_by"] == "chen.manager"
    with pytest.raises(PermissionError):
        execute_approved(gw, store, case_id, plan.snapshot.as_of)


def test_recheck_closes_case_when_stock_arrived(case_id, gw, store, plan, odoo):
    decide(store, case_id, "chen.manager", "approve")
    _set_stock(odoo, gw, 50000)                 # stock arrived after approval
    assert execute_approved(gw, store, case_id, plan.snapshot.as_of)["outcome"] == "CLOSED_NO_ACTION"
    assert store.one("SELECT COUNT(*) n FROM draft_order WHERE source LIKE 'case:%'")["n"] == 0


def test_approval_is_bound_to_the_approved_quantity(case_id, gw, store, plan, odoo):
    """Week 14: manager approved N units; if the re-check needs more, approval is withdrawn."""
    decide(store, case_id, "chen.manager", "approve")
    approved = get_case(store, case_id)["shortage_qty"]
    on_hand = current_supply(gw, CELL)["on_hand"]
    _set_stock(odoo, gw, max(on_hand - 2000, 0))         # stock fell after the approval
    out = execute_approved(gw, store, case_id, plan.snapshot.as_of)
    assert out["outcome"] == "QTY_CHANGED" and out["new_qty"] > out["approved_qty"]
    case = get_case(store, case_id)
    assert case["status"] == "NEEDS_VERIFICATION" and case["shortage_qty"] > approved
    assert events(store, "STATUS_NEEDS_VERIFICATION")
    assert store.one("SELECT COUNT(*) n FROM draft_order WHERE source LIKE 'case:%'")["n"] == 0
    decide(store, case_id, "chen.manager", "verified")        # human looks again
    decide(store, case_id, "chen.manager", "approve")         # and approves the new number
    done = execute_approved(gw, store, case_id, plan.snapshot.as_of)
    assert done["outcome"] in {"RECORDED", "VALUE_LIMIT", "WAITING_FINANCE"}
    if done["outcome"] == "RECORDED":
        assert done["qty"] == out["new_qty"]


def test_value_limit_sends_back_to_human(case_id, gw, store, plan, monkeypatch):
    monkeypatch.setattr(ev_mod, "RFQ_VALUE_LIMIT_TWD", 1000)
    decide(store, case_id, "chen.manager", "approve")
    assert execute_approved(gw, store, case_id, plan.snapshot.as_of)["outcome"] == "VALUE_LIMIT"
    assert get_case(store, case_id)["status"] == "NEEDS_VERIFICATION"


def test_event_without_plan_needs_verification(gw, store, odoo, dataset):
    detect_po_changes(gw, store)
    _delay(odoo, gw)
    out = handle_event(gw, store, detect_po_changes(gw, store)[0], dataset.as_of)
    assert out["outcome"] == "NEEDS_VERIFICATION"
    assert m2o_id([5, "x"]) == 5 and m2o_id(False) is None
