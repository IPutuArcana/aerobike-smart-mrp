"""Cross-division rules: Sales, Production, Warehouse and Finance around the MRP core.

Each division has its own rule, its own case kind and its own approver; the
tests also check the hand-offs (Sales -> Production, Warehouse -> Procurement,
Procurement -> Finance, Procurement -> Warehouse, Warehouse + Purchase -> Finance).
"""

from __future__ import annotations

import argparse

import pytest

from aerobike import cli
from aerobike.agent.graph import ScriptedPlanner, run_agent
from aerobike.agent.tools import AgentContext, execute_tool, missing_drafts
from aerobike.divisions import finance, sales, warehouse
from aerobike.divisions.kpi import division_kpis
from aerobike.divisions.production import capacity_check, parents_of
from aerobike.divisions.storage import cap_target, peak_projection
from aerobike.exceptions.cases import decide, get_case
from aerobike.exceptions.events import current_supply, detect_po_changes, execute_approved, handle_event
from aerobike.planning import run as run_mod
from aerobike.planning.ingest import BomRow
from aerobike.planning.inventory import item_params
from tests.conftest import BASELINES, events

CELL = "LI-CELL-21700"


def _args(plan) -> argparse.Namespace:
    return argparse.Namespace(as_of=plan.snapshot.as_of)


@pytest.fixture
def drafted(plan, gw, store):
    ctx = AgentContext(gw, store, plan)
    assert run_agent(ctx, ScriptedPlanner(ctx))["missing"] == []
    return ctx


# ---------------- Production ----------------
def test_capacity_check_fits_and_overflows():
    ok = capacity_check({"A": 200, "B": 100}, 360)
    assert not ok.over and ok.utilization == pytest.approx(0.8333, abs=1e-4)
    over = capacity_check({"A": 300, "B": 100}, 360)
    assert over.over and over.over_by == 40
    with pytest.raises(ValueError):
        capacity_check({"A": -1}, 360)
    with pytest.raises(ValueError):
        capacity_check({"A": 1}, 0)


def test_parents_of_walks_every_level():
    bom = [BomRow("BIKE", "PACK", 1), BomRow("PACK", "CELL", 40), BomRow("BIKE2", "PACK", 1)]
    assert parents_of("CELL", bom) == ["BIKE", "BIKE2", "PACK"]
    assert parents_of("BIKE", bom) == []


def test_planning_records_capacity_and_opens_case_when_over(gw, store, dataset, monkeypatch):
    monkeypatch.setattr(run_mod, "capacity_check", lambda bikes: capacity_check(bikes, 300))
    res = run_mod.run_planning(gw, store, dataset.as_of, BASELINES)
    assert res.capacity["over_by"] > 0
    case = store.one("SELECT * FROM exception_case WHERE kind='CAPACITY'")
    assert case["status"] == "READY_FOR_REVIEW" and case["product_code"] == "ASSEMBLY-LINE"
    with pytest.raises(PermissionError):
        decide(store, case["id"], "chen.manager", "approve")
    assert decide(store, case["id"], "wang.planner", "approve")["status"] == "APPROVED"


def test_normal_month_fits_the_line(plan, store):
    assert plan.capacity["load"] == pytest.approx(332) and plan.capacity["over_by"] == 0
    assert "CAPACITY_CHECK" in events(store, "CAPACITY_CHECK")
    assert store.one("SELECT COUNT(*) n FROM exception_case WHERE kind='CAPACITY'")["n"] == 0


# ---------------- Warehouse: storage ----------------
def test_cap_target_limits_target_but_never_below_rop():
    p = item_params(CELL, 13_280, 900, 40, 4)
    capped, limit = cap_target(p, {CELL: 30_000})
    assert limit == 30_000 and capped.target == 30_000 and capped.rop == p.rop
    tight, _ = cap_target(p, {CELL: 1_000})
    assert tight.target == p.rop                       # never below the reorder point
    other, none = cap_target(item_params("X", 10, 1, 5, 1), {CELL: 30_000})
    assert none is None and other.target > 0


def test_plan_caps_cell_target_at_storage_limit(plan):
    cell = plan.items[CELL]
    assert cell.params.target <= 30_000 and cell.sources["storage_cap"] == 30_000


def test_peak_projection():
    assert peak_projection(9_000, 12_600, 14_442, 30_000)["over_by"] == 6_042


# ---------------- Sales -> Production ----------------
def test_large_order_opens_demand_spike_for_planner(plan, gw, store, odoo):
    cli.cmd_sales_order(odoo, _args(plan))
    evs = sales.detect_sales_orders(gw, store, plan.snapshot.as_of)
    assert len(evs) == 1
    out = sales.handle_sale_order(gw, store, evs[0], plan.snapshot.as_of)
    assert out["outcome"] == "CASE_OPENED"
    case = get_case(store, out["cases"][0])
    assert case["kind"] == "DEMAND_SPIKE" and case["severity"] == "Critical"
    line = out["lines"][0]
    assert line["capacity"]["load"] == pytest.approx(452) and line["capacity"]["over_by"] > 0
    with pytest.raises(PermissionError):
        decide(store, case["id"], "tsai.sales", "approve")   # Sales cannot approve its own spike
    assert sales.handle_sale_order(gw, store, evs[0], plan.snapshot.as_of)["outcome"] == "DUPLICATE_IGNORED"
    assert sales.detect_sales_orders(gw, store, plan.snapshot.as_of) == []


def test_normal_size_order_is_not_a_spike(plan, gw, store, odoo, monkeypatch):
    monkeypatch.setattr(cli, "SPIKE_QTY", 10)
    cli.cmd_sales_order(odoo, _args(plan))
    ev = sales.detect_sales_orders(gw, store, plan.snapshot.as_of)[0]
    out = sales.handle_sale_order(gw, store, ev, plan.snapshot.as_of)
    assert out["outcome"] == "NORMAL_ORDER" and out["cases"] == []


def test_history_orders_are_not_events(plan, gw, store):
    assert sales.detect_sales_orders(gw, store, plan.snapshot.as_of) == []


# ---------------- Warehouse -> Procurement ----------------
def test_short_receipt_opens_case_and_rechecks_procurement(drafted, plan, gw, store, odoo):
    cli.cmd_receive(odoo, _args(plan))
    evs = warehouse.detect_receipts(gw, store, plan.snapshot.as_of)
    assert len(evs) == 1
    out = warehouse.handle_receipt(gw, store, evs[0], plan.snapshot.as_of)
    assert out["outcome"] == "CASE_OPENED" and out["missing"] == 75
    assert out["recheck"] is not None and out["supply_case"] is None    # enough wheel sets anyway
    case = get_case(store, out["case_id"])
    with pytest.raises(PermissionError):
        decide(store, case["id"], "chen.manager", "approve")
    assert decide(store, case["id"], "lee.warehouse", "approve")["status"] == "APPROVED"


def test_full_receipt_is_ok(drafted, plan, gw, store, odoo, monkeypatch):
    monkeypatch.setattr(cli, "RECEIVE_SHARE", 1.0)
    cli.cmd_receive(odoo, _args(plan))
    out = warehouse.handle_receipt(gw, store, warehouse.detect_receipts(gw, store, plan.snapshot.as_of)[0],
                                   plan.snapshot.as_of)
    assert out["outcome"] == "RECEIPT_OK" and out["case_id"] is None


def test_short_cell_receipt_hands_off_a_supplier_shortage(plan, gw, store, odoo):
    supply = current_supply(gw, CELL)
    qty, _, line_id = max(supply["incoming"], key=lambda x: x[0])
    move = odoo.execute("stock.move", "create", {
        "product_id": supply["product_id"], "quantity": 5_000.0, "state": "done", "purchase_line_id": line_id,
        "date": plan.snapshot.as_of.strftime("%Y-%m-%d %H:%M:%S"), "location_usage": "supplier"})
    ev = {"event_id": f"RCV-{move}", "move_id": move, "po_line_id": line_id, "product_code": CELL}
    out = warehouse.handle_receipt(gw, store, ev, plan.snapshot.as_of)
    assert out["missing"] == qty - 5_000 and out["supply_case"] is not None
    assert get_case(store, out["supply_case"])["kind"] == "SUPPLIER_SHORTAGE"


# ---------------- Procurement -> Finance (two keys) and -> Warehouse ----------------
@pytest.fixture
def approved_cell_case(drafted, plan, gw, store, odoo):
    detect_po_changes(gw, store)
    supply = current_supply(gw, CELL)
    _, _, line_id = max(supply["incoming"], key=lambda x: x[0])
    odoo.execute("purchase.order.line", "write", [line_id], {"date_planned": "2027-01-15 09:00:00"})
    odoo.execute("product.supplierinfo", "write", [supply["seller"]["id"]], {"delay": 40})
    case_id = handle_event(gw, store, detect_po_changes(gw, store)[0], plan.snapshot.as_of)["case_id"]
    evidence = get_case(store, case_id)["evidence_json"]
    assert "affected_work" in evidence and "BAT-PACK-36V" in evidence      # Production impact listed
    decide(store, case_id, "chen.manager", "approve")
    return case_id


def test_emergency_rfq_over_budget_needs_finance(approved_cell_case, plan, gw, store):
    first = execute_approved(gw, store, approved_cell_case, plan.snapshot.as_of)
    assert first["outcome"] == "WAITING_FINANCE"
    again = execute_approved(gw, store, approved_cell_case, plan.snapshot.as_of)
    assert again == {"outcome": "WAITING_FINANCE", "budget_case": first["budget_case"]}
    with pytest.raises(PermissionError):
        decide(store, first["budget_case"], "chen.manager", "approve")   # no self-approval of spend
    decide(store, first["budget_case"], "huang.finance", "approve")
    done = execute_approved(gw, store, approved_cell_case, plan.snapshot.as_of)
    assert done["outcome"] == "RECORDED" and done["qty"] == 14_441   # the approved qty
    assert get_case(store, first["budget_case"])["status"] == "RECORDED"
    storage = get_case(store, done["storage_case"])
    assert storage["kind"] == "STORAGE_LIMIT" and storage["shortage_qty"] == pytest.approx(6_041)


def test_finance_rejection_sends_case_back(approved_cell_case, plan, gw, store):
    budget_case = execute_approved(gw, store, approved_cell_case, plan.snapshot.as_of)["budget_case"]
    decide(store, budget_case, "huang.finance", "reject", "No budget this month")
    out = execute_approved(gw, store, approved_cell_case, plan.snapshot.as_of)
    assert out["outcome"] == "FINANCE_REJECTED"
    assert get_case(store, approved_cell_case)["status"] == "NEEDS_VERIFICATION"
    assert get_case(store, budget_case)["status"] == "RECORDED"
    assert store.one("SELECT COUNT(*) n FROM draft_order WHERE source LIKE 'case:%'")["n"] == 0


def test_agent_draft_over_budget_goes_to_finance(plan, gw, store):
    ctx = AgentContext(gw, store, plan, budget=1.0)
    out = execute_tool(ctx, "create_draft_purchase_request", {"product_code": "CTRL-36V"})
    assert out["ok"] and out["created"] is None and out["flagged_case"]
    assert get_case(store, out["flagged_case"])["kind"] == "BUDGET_OVERRUN"
    assert "CTRL-36V" not in missing_drafts(ctx)


def test_committed_spend_counts_plan_drafts(drafted, plan, gw):
    spend = finance.committed_spend(gw, plan.snapshot.as_of)
    assert spend["total"] == pytest.approx(405 * 1500 + 164 * 7800 + 372 * 2200)


# ---------------- Finance: 3-way match ----------------
def test_three_way_match_rules():
    assert finance.three_way_match(100, 100, 100, 10, 10.2).issues == ()        # exactly 2% is fine
    m = finance.three_way_match(100, 80, 100, 10, 10.5)
    assert len(m.issues) == 2 and "received 80" in m.issues[0] and "+5.0%" in m.issues[1]
    assert "ordered 100" in finance.three_way_match(100, 120, 120, 10, 10).issues[0]
    with pytest.raises(ValueError):
        finance.three_way_match(-1, 0, 0, 0, 0)


def test_bill_mismatch_opens_case_for_finance(drafted, plan, gw, store, odoo):
    cli.cmd_receive(odoo, _args(plan))
    cli.cmd_bill(odoo, _args(plan))
    ev = finance.detect_bills(gw, store)[0]
    out = finance.handle_bill(gw, store, ev)
    assert out["outcome"] == "CASE_OPENED"
    case = get_case(store, out["case_id"])
    assert case["kind"] == "MATCH_EXCEPTION" and case["shortage_qty"] == 75
    with pytest.raises(PermissionError):
        decide(store, case["id"], "lee.warehouse", "approve")
    assert finance.detect_bills(gw, store) == []
    assert finance.handle_bill(gw, store, ev)["outcome"] == "DUPLICATE_IGNORED"


def test_bill_that_matches_is_ok(drafted, plan, gw, store, odoo, monkeypatch):
    monkeypatch.setattr(cli, "RECEIVE_SHARE", 1.0)
    monkeypatch.setattr(cli, "BILL_PRICE_UPLIFT", 1.0)
    cli.cmd_receive(odoo, _args(plan))
    cli.cmd_bill(odoo, _args(plan))
    out = finance.handle_bill(gw, store, finance.detect_bills(gw, store)[0])
    assert out["outcome"] == "MATCH_OK" and out["case_id"] is None


def test_gateway_reads_bills_but_cannot_write_them(gw):
    from aerobike.odoo.gateway import GuardrailViolation
    assert gw.call("account.move", "search_count", []) == 0
    with pytest.raises(GuardrailViolation):
        gw.call("account.move", "action_post", [1])


# ---------------- AI resilience (defect D9) ----------------
class _FlakyLLM:
    def __init__(self, failures: int) -> None:
        self.failures, self.calls = failures, 0

    def invoke(self, messages):
        from langchain_core.messages import AIMessage
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("503 model overloaded")
        return AIMessage(content="ok")


def _planner(llm):
    from aerobike.agent.graph import GeminiPlanner
    p = object.__new__(GeminiPlanner)
    p.prompt, p.llm, p._sleep = "system", llm, lambda s: None
    return p


def test_gemini_planner_retries_transient_errors():
    llm = _FlakyLLM(failures=2)
    assert _planner(llm)([]).content == "ok" and llm.calls == 3


def test_gemini_planner_gives_up_after_three_attempts():
    llm = _FlakyLLM(failures=5)
    with pytest.raises(RuntimeError):
        _planner(llm)([])
    assert llm.calls == 3


# ---------------- KPI ----------------
def test_kpis_cover_every_division(drafted, plan, gw, store):
    k = division_kpis(gw, store, plan.snapshot.as_of)
    assert set(k) == {"Sales", "Production", "Warehouse", "Procurement", "Finance"}
    assert k["Production"]["utilization"] == "92%" and k["Procurement"]["open_draft_rfqs"] == 3
    assert k["Finance"]["inventory_value_twd"] > 0
