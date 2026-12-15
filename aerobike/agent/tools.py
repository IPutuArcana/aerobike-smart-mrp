"""The agent's allowlisted tools. Gemini chooses tools; Python does the work.

Safety lives in code, not in the prompt (proposal slide 11, Week 8 lesson):
  * only the tools in TOOLS exist; any other name is refused and audited
  * arguments are validated by Pydantic (extra fields forbidden): the model can
    name a product but can never set a quantity, price or supplier
  * quantities come from the deterministic netting of this run
  * drafts only, through OdooGateway; one draft per (run, item)
  * a draft above the value limit is flagged for a human, not created
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aerobike.catalog import BUY, MAKE
from aerobike.config import MONTHLY_PURCHASE_BUDGET_TWD, ORIGIN_PREFIX, RFQ_VALUE_LIMIT_TWD
from aerobike.divisions.finance import within_budget
from aerobike.exceptions.cases import open_case
from aerobike.governance.quality import StaleDataError, assert_fresh
from aerobike.governance.store import Store, utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import GuardrailViolation, OdooGateway
from aerobike.planning.bom import components_of, low_level_codes
from aerobike.planning.run import PlanResult

AGENT_ACTOR = "gemini-agent"


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CodeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9-]{1,30}$",
                              description="Product default_code, e.g. CTRL-36V")
    reason: str = Field(default="", max_length=300, description="One short sentence")


class FinishArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(max_length=1500, description="Plain-language summary for the planner")


@dataclass
class AgentContext:
    gw: OdooGateway
    store: Store
    plan: PlanResult
    value_limit: float = RFQ_VALUE_LIMIT_TWD
    budget: float = MONTHLY_PURCHASE_BUDGET_TWD
    done: bool = False
    summary: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)


def _drafted(ctx: AgentContext, code: str) -> bool:
    return ctx.store.one("SELECT 1 FROM draft_order WHERE run_id=? AND code=? AND source='agent'",
                         (ctx.plan.run_id, code)) is not None


def _record_draft(ctx: AgentContext, code: str, model: str, odoo_id: int, qty: float,
                  value: float) -> None:
    ctx.store.conn.execute(
        "INSERT INTO draft_order(run_id, code, odoo_model, odoo_id, qty, value_twd, source, "
        "created_by, created_at) VALUES (?,?,?,?,?,?,'agent',?,?)",
        (ctx.plan.run_id, code, model, odoo_id, qty, value, AGENT_ACTOR, utc_now()))


def _requirement(ctx: AgentContext, code: str, kind: str) -> Any:
    assert_fresh(ctx.plan.snapshot.snapshot_at)        # no drafts from stale data
    item = ctx.plan.items.get(code)
    if item is None:
        raise ValueError(f"{code} is not in this planning run")
    if item.kind != kind:
        other = "create_draft_purchase_request" if item.kind == BUY else "create_draft_work_order"
        raise ValueError(f"{code} is a {item.kind} item; use {other}")
    if item.net.order_qty <= 0:
        raise ValueError(f"{code} has no net requirement (available {item.net.available:g} "
                         f">= ROP {item.net.rop:g}); nothing to order")
    if _drafted(ctx, code):
        raise ValueError(f"{code} already has a draft in run {ctx.plan.run_id}")
    open_draft = _open_draft_in_odoo(ctx, item)
    if open_draft:
        raise ValueError(f"{code} already has open draft {open_draft} from an earlier run; "
                         "the planner must confirm or cancel it first")
    return item


def _open_draft_in_odoo(ctx: AgentContext, item: Any) -> str | None:
    """Cross-run duplicate control: never stack a second draft on an open one."""
    pid = ctx.plan.snapshot.items[item.code].id
    if item.kind == MAKE:
        rows = ctx.gw.search_read("mrp.production", [["state", "=", "draft"], ["product_id", "=", pid],
                                                     ["origin", "ilike", ORIGIN_PREFIX]], ["origin"], limit=1)
        return f"mrp.production {rows[0]['id']}" if rows else None
    drafts = ctx.gw.search_read("purchase.order", [["state", "=", "draft"],
                                                   ["origin", "ilike", ORIGIN_PREFIX]], ["id"])
    if not drafts:
        return None
    lines = ctx.gw.search_read("purchase.order.line", [["order_id", "in", [d["id"] for d in drafts]],
                                                       ["product_id", "=", pid]], ["order_id"], limit=1)
    return f"purchase.order {m2o_id(lines[0]['order_id'])}" if lines else None


def list_requirements(ctx: AgentContext, _: NoArgs) -> dict[str, Any]:
    levels = low_level_codes(ctx.plan.snapshot.bom)
    rows = [{"product_code": p.code, "kind": p.kind, "bom_level": levels.get(p.code, 0),
             "net_order_qty": p.net.order_qty, "severity": p.net.severity,
             "available": p.net.available, "rop": p.net.rop}
            for p in sorted(ctx.plan.items.values(), key=lambda p: (levels.get(p.code, 0), p.code))]
    return {"run_id": ctx.plan.run_id, "items": rows}


def get_bom(ctx: AgentContext, args: CodeArgs) -> dict[str, Any]:
    kids = components_of(args.product_code, ctx.plan.snapshot.bom)
    return {"product_code": args.product_code,
            "components": [{"product_code": c, "qty_per_unit": q} for c, q in kids]}


def create_draft_work_order(ctx: AgentContext, args: CodeArgs) -> dict[str, Any]:
    item = _requirement(ctx, args.product_code, MAKE)
    master = ctx.plan.snapshot.items[item.code]
    prod = ctx.gw.read("product.product", "read", [master.id], fields=["product_tmpl_id"])[0]
    boms = ctx.gw.search_read("mrp.bom", [["product_tmpl_id", "=", m2o_id(prod["product_tmpl_id"])]],
                              ["id"], limit=1)
    vals = {"product_id": master.id, "product_qty": item.net.order_qty,
            "origin": ctx.plan.run_id, "bom_id": boms[0]["id"] if boms else False}
    mo_id = ctx.gw.create_draft("mrp.production", vals)
    _record_draft(ctx, item.code, "mrp.production", mo_id, item.net.order_qty,
                  item.net.order_qty * master.cost)
    return {"created": "mrp.production", "id": mo_id, "product_code": item.code,
            "qty": item.net.order_qty, "state": "draft"}


def create_draft_purchase_request(ctx: AgentContext, args: CodeArgs) -> dict[str, Any]:
    item = _requirement(ctx, args.product_code, BUY)
    master = ctx.plan.snapshot.items[item.code]
    price = master.price or master.cost
    value = item.net.order_qty * price
    if value > ctx.value_limit:
        case_id, _ = open_case(ctx.store, f"AGENT:{item.code}:{ctx.plan.run_id}", "AGENT_FLAG",
                               item.code, "Warning", "READY_FOR_REVIEW", item.net.order_qty,
                               {"run_id": ctx.plan.run_id, "value_twd": value,
                                "limit_twd": ctx.value_limit}, AGENT_ACTOR)
        return {"created": None, "flagged_case": case_id,
                "reason": f"value {value:,.0f} TWD above limit; sent to a human"}
    if not master.supplier_id:
        raise ValueError(f"{item.code} has no approved supplier")
    ok, spend = within_budget(ctx.gw, value, ctx.plan.snapshot.as_of, ctx.budget)   # Finance
    if not ok:
        case_id, _ = open_case(ctx.store, f"BUDGET:{item.code}:{ctx.plan.run_id}", "BUDGET_OVERRUN",
                               item.code, "Warning", "READY_FOR_REVIEW", item.net.order_qty,
                               {"run_id": ctx.plan.run_id, **spend}, AGENT_ACTOR)
        return {"created": None, "flagged_case": case_id,
                "reason": "would exceed the monthly purchasing budget; sent to Finance"}
    po_id = ctx.gw.create_draft("purchase.order", {
        "partner_id": master.supplier_id, "origin": ctx.plan.run_id,
        "order_line": [(0, 0, {"product_id": master.id, "product_qty": item.net.order_qty,
                               "price_unit": price})]})
    _record_draft(ctx, item.code, "purchase.order", po_id, item.net.order_qty, value)
    return {"created": "purchase.order", "id": po_id, "product_code": item.code,
            "qty": item.net.order_qty, "value_twd": round(value), "state": "draft"}


def flag_exception(ctx: AgentContext, args: CodeArgs) -> dict[str, Any]:
    case_id, created = open_case(ctx.store, f"AGENT:{args.product_code}:{ctx.plan.run_id}",
                                 "AGENT_FLAG", args.product_code, "Warning", "READY_FOR_REVIEW",
                                 0.0, {"run_id": ctx.plan.run_id, "reason": args.reason}, AGENT_ACTOR)
    return {"case_id": case_id, "created": created}


def finish(ctx: AgentContext, args: FinishArgs) -> dict[str, Any]:
    ctx.done, ctx.summary = True, args.summary
    ctx.store.audit(AGENT_ACTOR, "AGENT_SUMMARY", {"run_id": ctx.plan.run_id, "summary": args.summary})
    return {"finished": True}


TOOLS: dict[str, tuple[type[BaseModel], Callable[[AgentContext, Any], dict[str, Any]], str]] = {
    "list_requirements": (NoArgs, list_requirements,
                          "List every planned item with its BOM level, net order quantity and severity."),
    "get_bom": (CodeArgs, get_bom, "Show the direct components of one product (one BOM level)."),
    "create_draft_work_order": (CodeArgs, create_draft_work_order,
                                "Create a DRAFT manufacturing order for a make item with a net requirement."),
    "create_draft_purchase_request": (CodeArgs, create_draft_purchase_request,
                                      "Create a DRAFT purchase order (RFQ) for a bought item with a net requirement."),
    "flag_exception": (CodeArgs, flag_exception,
                       "Ask a human to look at a product (missing data, unusual numbers)."),
    "finish": (FinishArgs, finish, "End the run with a short summary for the planner."),
}


def execute_tool(ctx: AgentContext, name: str, raw_args: dict[str, Any] | None) -> dict[str, Any]:
    """Run one tool call with every guardrail; never raises to the agent loop."""
    entry = TOOLS.get(name)
    if entry is None:
        ctx.store.audit(AGENT_ACTOR, "GUARDRAIL_BLOCKED", {"tool": name, "reason": "not on allowlist"})
        result: dict[str, Any] = {"ok": False, "error": f"tool {name} does not exist"}
    else:
        model, fn, _ = entry
        try:
            result = {"ok": True, **fn(ctx, model.model_validate(raw_args or {}))}
        except ValidationError as exc:
            ctx.store.audit(AGENT_ACTOR, "TOOL_ARGS_REJECTED", {"tool": name, "errors": exc.errors(
                include_url=False, include_input=False)})
            result = {"ok": False, "error": f"invalid arguments: {exc.error_count()} error(s)"}
        except (ValueError, GuardrailViolation, StaleDataError) as exc:
            result = {"ok": False, "error": str(exc)}
    ctx.trace.append({"tool": name, "args": raw_args, "result": result})
    ctx.store.audit(AGENT_ACTOR, "TOOL_CALL", {"tool": name, "args": raw_args,
                                               "ok": result.get("ok")})
    return result


def tool_result_text(result: dict[str, Any]) -> str:
    return json.dumps(result, default=str)


def missing_drafts(ctx: AgentContext) -> list[str]:
    """Deterministic check after the agent: every requirement must be drafted or flagged."""
    flagged = {r["product_code"] for r in ctx.store.rows(
        "SELECT product_code FROM exception_case WHERE kind IN ('AGENT_FLAG','BUDGET_OVERRUN') "
        "AND evidence_json LIKE ?",
        (f'%"{ctx.plan.run_id}"%',))}
    return [p.code for p in ctx.plan.requirements if not _drafted(ctx, p.code) and p.code not in flagged]
