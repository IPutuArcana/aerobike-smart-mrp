"""Agent guardrails, end-to-end planning pipeline, and the CLI demo."""

from __future__ import annotations

import itertools
import json
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage

from aerobike import cli
from aerobike.agent import llm
from aerobike.agent.graph import ScriptedPlanner, run_agent
from aerobike.agent.tools import AgentContext, execute_tool
from aerobike.data.loader import AlreadySeeded, load
from aerobike.planning.run import run_planning
from tests.conftest import BASELINES, events


def _ctx(gw, store, plan, **kw):
    return AgentContext(gw, store, plan, **kw)


class StubLLM:
    """Plays back fixed tool calls, like a misbehaving model would."""

    def __init__(self, calls):
        self.calls, self.ids = iter(calls), itertools.count(1)

    def __call__(self, messages):
        name, args = next(self.calls, ("finish", {"summary": "end"}))
        return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{next(self.ids)}"}])


# ---------- agent ----------
def test_scripted_agent_drafts_exactly_the_requirements(gw, store, plan, odoo):
    ctx = _ctx(gw, store, plan)
    out = run_agent(ctx, ScriptedPlanner(ctx))
    assert out["status"] == "DONE" and out["missing"] == []
    drafts = store.rows("SELECT code, qty, odoo_model, odoo_id FROM draft_order WHERE run_id=?", (plan.run_id,))
    assert {d["code"]: d["qty"] for d in drafts} == {p.code: p.net.order_qty for p in plan.requirements}
    for d in drafts:
        rec = odoo.execute(d["odoo_model"], "read", [d["odoo_id"]], fields=["state", "origin"])[0]
        assert rec == {"id": d["odoo_id"], "state": "draft", "origin": plan.run_id}


def test_guardrails_stop_a_misbehaving_model(gw, store, plan):
    bad = [("confirm_purchase_order", {"id": 1}),
           ("create_draft_purchase_request", {"product_code": "CTRL-36V", "qty": 99999}),
           ("create_draft_work_order", {"product_code": "CTRL-36V"}),
           ("create_draft_purchase_request", {"product_code": "BMS-10S"}),
           ("create_draft_purchase_request", {"product_code": "'; DROP TABLE x;--"}),
           ("create_draft_purchase_request", {"product_code": "GHOST-1"})]
    ctx = _ctx(gw, store, plan)
    out = run_agent(ctx, StubLLM(bad))
    assert all(not t["result"]["ok"] for t in out["trace"][:-1])
    assert store.one("SELECT COUNT(*) n FROM draft_order")["n"] == 0
    assert events(store, "GUARDRAIL_BLOCKED") and len(events(store, "TOOL_ARGS_REJECTED")) == 2
    assert out["missing"] and events(store, "AGENT_INCOMPLETE")


def test_ai_unavailable_creates_nothing(gw, store, plan):
    def down(_):
        raise TimeoutError

    out = run_agent(_ctx(gw, store, plan), down)
    assert out["status"] == "AI_UNAVAILABLE" and store.one("SELECT COUNT(*) n FROM draft_order")["n"] == 0


def test_step_limit(gw, store, plan):
    out = run_agent(_ctx(gw, store, plan), StubLLM([("list_requirements", {})] * 50), max_steps=3)
    assert out["status"] == "MAX_STEPS" and out["steps"] == 3


def test_no_double_draft_across_runs(gw, store, plan, dataset):
    ctx = _ctx(gw, store, plan)
    run_agent(ctx, ScriptedPlanner(ctx))
    plan2 = run_planning(gw, store, dataset.as_of, BASELINES)
    ctx2 = _ctx(gw, store, plan2)
    out = run_agent(ctx2, ScriptedPlanner(ctx2))
    errors = [t["result"]["error"] for t in out["trace"] if not t["result"]["ok"]]
    assert errors and all("open draft" in e for e in errors)


def test_value_limit_flags_instead_of_ordering(gw, store, plan):
    ctx = _ctx(gw, store, plan, value_limit=1000)
    res = execute_tool(ctx, "create_draft_purchase_request", {"product_code": "CTRL-36V"})
    assert res["created"] is None and res["flagged_case"]
    flagged = execute_tool(ctx, "flag_exception", {"product_code": "WHL-SET", "reason": "check"})
    assert flagged["ok"] and flagged["created"]


def test_stale_plan_cannot_create_drafts(gw, store, plan):
    old = replace(plan.snapshot, snapshot_at="2026-01-01T00:00:00.000000Z")
    stale = replace(plan, snapshot=old) if hasattr(plan, "__dataclass_fields__") else plan
    res = execute_tool(_ctx(gw, store, stale), "create_draft_purchase_request", {"product_code": "CTRL-36V"})
    assert not res["ok"] and "old" in res["error"]


def test_tool_schemas_expose_no_quantity_or_price():
    specs = llm.tool_specs()
    assert {s["function"]["name"] for s in specs} >= {"get_bom", "create_draft_work_order", "finish"}
    text = json.dumps(specs)
    assert "qty" not in text and "price" not in text


def test_explainer_appends_sources(monkeypatch):
    class Fake:
        def invoke(self, prompt):
            assert "Use ONLY the numbers" in prompt
            return AIMessage(content="Cells arrive late.")

    monkeypatch.setattr(llm, "chat_model", lambda name: Fake())
    note = llm.make_explainer("x")({"run_id": "R1", "incoming_lines": [7], "stock_read_at": "t"})
    assert note.startswith("Cells arrive late.") and "Sources: planning run R1" in note


# ---------- pipeline ----------
def test_pipeline_writes_params_and_lineage(plan, store, odoo):
    assert plan.status == "DONE" and len(plan.items) == 11
    rows = store.rows("SELECT * FROM item_plan WHERE run_id=?", (plan.run_id,))
    assert len(rows) == 11 and all(json.loads(r["sources_json"])["snapshot_at"] for r in rows)
    cell = json.loads(next(r for r in rows if r["code"] == "LI-CELL-21700")["sources_json"])
    assert cell["lead_po_ids"] and cell["incoming_po_ids"]
    applied = next(p for p in plan.items.values() if p.param_status == "APPLIED")
    op = odoo.execute("stock.warehouse.orderpoint", "search_read",
                      [["product_id", "=", plan.snapshot.items[applied.code].id]],
                      fields=["product_min_qty"])[0]
    assert op["product_min_qty"] == applied.params.rop
    pending = [p.code for p in plan.items.values() if p.param_status == "PENDING_REVIEW"]
    jumps = [r["product_code"] for r in store.rows("SELECT product_code FROM exception_case WHERE kind='PARAM_JUMP'")]
    assert pending and sorted(pending) == sorted(jumps)


def test_pipeline_blocks_without_sales_history(gw, store, odoo, dataset):
    odoo.execute("sale.order", "unlink", odoo.execute("sale.order", "search", []))
    res = run_planning(gw, store, dataset.as_of, BASELINES)
    assert res.status == "BLOCKED" and not res.items and not events(store, "ODOO_ORDERPOINT_SET")


def test_pipeline_keeps_previous_params_when_forecast_error_high(gw, store, dataset):
    def wild(train, h):
        return [train[-1][1] * 5] * h

    res = run_planning(gw, store, dataset.as_of, {"wild": wild})
    assert all(p.param_status == "KEPT_PREVIOUS" for p in res.items.values())
    assert res.items["CTRL-36V"].params.rop == dataset.orderpoints["CTRL-36V"][0]
    assert not events(store, "ODOO_ORDERPOINT_SET")


def test_item_without_supplier_is_not_planned(gw, store, odoo, dataset):
    odoo.execute("product.supplierinfo", "unlink",
                 odoo.execute("product.supplierinfo", "search", [["min_qty", "=", 30]]))
    res = run_planning(gw, store, dataset.as_of, BASELINES)
    assert "WHL-SET" not in res.items
    assert store.one("SELECT status FROM exception_case WHERE kind='DATA_QUALITY'")["status"] == "NEEDS_VERIFICATION"


def test_seeding_twice_is_refused(odoo, dataset):
    with pytest.raises(AlreadySeeded):
        load(odoo, dataset)


# ---------- CLI ----------
def test_cli_demo_memory_backend(monkeypatch, capsys):
    monkeypatch.setenv("AEROBIKE_BACKEND", "memory")
    monkeypatch.setenv("AEROBIKE_STORE", ":memory:")
    assert cli.main(["demo", "--agent", "scripted", "--no-prophet", "--no-ai"]) == 0
    out = capsys.readouterr().out
    assert "CASE_OPENED" in out and "DUPLICATE_IGNORED" in out and "refused" in out
    assert "'outcome': 'RECORDED'" in out
    assert cli.main(["cases"]) == 0
    assert cli.main(["decide", "99", "--user", "chen.manager", "--decision", "approve"]) == 2
