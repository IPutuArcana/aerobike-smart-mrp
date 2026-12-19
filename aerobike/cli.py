"""Command line for the Aerobike Smart MRP prototype.

    python -m aerobike.cli seed                    load synthetic history into Odoo
    python -m aerobike.cli plan --agent gemini     steps 1-5 (forecast ... draft orders)
    python -m aerobike.cli supplier-delay          buyer enters a supplier delay notice
    python -m aerobike.cli events                  every division's detector + supplier changes
    python -m aerobike.cli cases                   list exception cases
    python -m aerobike.cli decide 3 --user chen.manager --decision approve
    python -m aerobike.cli act 3                   execute an approved case (draft RFQ)
    python -m aerobike.cli sales-order             Sales: a dealer places a very large order
    python -m aerobike.cli receive                 Warehouse: short delivery of wheel sets
    python -m aerobike.cli bill                    Finance: supplier bill for the full order, higher price
    python -m aerobike.cli kpi                     KPIs per division
    python -m aerobike.cli audit                   show the audit trail
    python -m aerobike.cli demo                    the whole story in one run
    python -m aerobike.cli watch --interval 60     scheduler: monthly plan + detectors, no typing
    python -m aerobike.cli replay                  what-if: static vs dynamic ROP over 12 months

AEROBIKE_BACKEND=odoo talks to Odoo 17 over JSON-RPC. AEROBIKE_BACKEND=memory uses
the in-memory stand-in (simulation; data lives only for one command, so use demo).
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from datetime import datetime
from typing import Any, Callable

from aerobike.config import ORIGIN_PREFIX, Settings, load_settings
from aerobike.data.generator import AS_OF, generate
from aerobike.data.loader import AlreadySeeded, load
from aerobike.divisions import finance, sales, warehouse
from aerobike.divisions.kpi import division_kpis
from aerobike.exceptions.cases import decide
from aerobike.exceptions.events import current_supply, detect_po_changes, execute_approved, handle_event
from aerobike.governance.store import Store
from aerobike.odoo import m2o_id
from aerobike.odoo.client import JsonRpcOdoo, OdooLike
from aerobike.odoo.gateway import OdooGateway
from aerobike.odoo.memory import InMemoryOdoo
from aerobike.planning import forecast as fc
from aerobike.planning import replay
from aerobike.planning.run import PlanResult, run_planning
from aerobike import scheduler
from aerobike.security import identity, odoo_roles

DELAY_PART, DELAY_NEW_DATE, DELAY_NEW_LEAD = "LI-CELL-21700", "2027-01-15 09:00:00", 40
SPIKE_CUSTOMER, SPIKE_PART, SPIKE_QTY = "Taipei Cycle Hub", "AB-TRAIL", 120
RECEIVE_PART, RECEIVE_SHARE = "WHL-SET", 0.80          # supplier delivers 80% of the order
BILL_PRICE_UPLIFT = 1.045                              # supplier bills 4.5% above the PO price
TS = "%Y-%m-%d %H:%M:%S"


def connect(settings: Settings) -> OdooLike:
    if settings.backend == "odoo":
        return JsonRpcOdoo(settings.odoo_url, settings.odoo_db, settings.odoo_user,
                           settings.odoo_password)
    return InMemoryOdoo()


def gateway(odoo: OdooLike, store: Store, actor: str = "aerobike.bot") -> OdooGateway:
    return OdooGateway(odoo, lambda kind, detail: store.audit(actor, kind, detail), actor)


def explainer(settings: Settings, use_ai: bool):
    if not (use_ai and settings.has_gemini_key):
        return None
    from aerobike.agent.llm import make_explainer
    return make_explainer(settings.gemini_model)


# ---------------- printing ----------------
def table(rows: list[dict[str, Any]], cols: list[str]) -> str:
    widths = {c: max(len(c), *(len(_fmt(r.get(c))) for r in rows)) if rows else len(c) for c in cols}
    line = "  ".join(c.ljust(widths[c]) for c in cols)
    body = ["  ".join(_fmt(r.get(c)).ljust(widths[c]) for c in cols) for r in rows]
    return "\n".join([line, "-" * len(line), *body])


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.1f}"
    return "" if v is None else str(v)


def print_plan(res: PlanResult) -> None:
    print(f"\nPlanning run {res.run_id}  status={res.status}")
    if res.quality.blocking or res.quality.warnings:
        print("Data quality:", json.dumps(res.quality.as_dict(), indent=1))
    for code, f in res.forecasts.items():
        mapes = ", ".join(f"{k} {v.mape:.1%}" for k, v in f.metrics.items())
        print(f"Forecast {code} {f.month:%Y-%m}: {f.forecast:g} units by {f.model} "
              f"(test MAPE: {mapes}; sigma {f.sigma:g})")
    rows = [{"item": p.code, "kind": p.kind, "D_next": p.params.monthly_demand,
             "L_days": p.params.lead_days, "sd_L": p.params.sigma_lead, "SS": p.params.safety_stock,
             "ROP": p.params.rop, "available": p.net.available, "order": p.net.order_qty,
             "severity": p.net.severity, "params": p.param_status} for p in res.items.values()]
    print(table(rows, list(rows[0]) if rows else []))
    if res.capacity:
        c = res.capacity
        print(f"Assembly line: {c['load']:g} bikes planned vs capacity {c['capacity']:g} "
              f"({c['utilization']:.0%})" + (f", OVER by {c['over_by']:g}" if c["over_by"] else ""))


def print_cases(store: Store) -> None:
    rows = store.rows("SELECT id, kind, product_code, severity, status, shortage_qty, decided_by, "
                      "version FROM exception_case ORDER BY id")
    print(table(rows, ["id", "kind", "product_code", "severity", "status", "shortage_qty",
                       "decided_by", "version"]))


# ---------------- commands ----------------
def cmd_seed(odoo: OdooLike, args: argparse.Namespace) -> None:
    try:
        ids = load(odoo, generate(args.seed))
        print(f"Seeded {len(ids)} products with 36 months of history (seed {args.seed}).")
    except AlreadySeeded as exc:
        print(f"Skipped: {exc}")


def cmd_plan(odoo, store, settings, args) -> PlanResult:
    models = dict(fc.MODELS)
    if args.no_prophet:
        models.pop("prophet")
    res = run_planning(gateway(odoo, store), store, args.as_of, models, apply_params=True)
    print_plan(res)
    if res.status == "DONE" and args.agent != "none":
        run_agent_step(odoo, store, settings, res, args.agent)
    return res


def run_agent_step(odoo, store, settings, res: PlanResult, mode: str) -> dict:
    from aerobike.agent.graph import GeminiPlanner, ScriptedPlanner, run_agent
    from aerobike.agent.tools import AgentContext

    ctx = AgentContext(gateway(odoo, store, "gemini-agent"), store, res)
    if mode == "gemini" and not settings.has_gemini_key:
        print("GEMINI_API_KEY not set: drafts wait for the agent (forecast and ROP are saved).")
        return {"status": "AI_UNAVAILABLE"}
    planner = GeminiPlanner(settings.gemini_model) if mode == "gemini" else ScriptedPlanner(ctx)
    out = run_agent(ctx, planner)
    label = "Gemini agent" if mode == "gemini" else "Scripted fallback (not AI)"
    print(f"\n{label}: status={out['status']} steps={out['steps']} missing={out['missing']}")
    for t in out["trace"]:
        res_txt = {k: v for k, v in t["result"].items() if k in ("ok", "created", "id", "qty", "error",
                                                               "flagged_case")}
        print(f"  {t['tool']}({json.dumps(t['args'])}) -> {res_txt}")
    if out["summary"]:
        print(f"Summary: {out['summary']}")
    return out


def cmd_supplier_delay(odoo: OdooLike, store: Store) -> None:
    """Simulates the buyer typing a supplier's delay notice into Odoo."""
    gw = gateway(odoo, store)
    supply = current_supply(gw, DELAY_PART)
    if not supply or not supply["incoming"]:
        print("No open purchase line to delay.")
        return
    qty, _, line_id = max(supply["incoming"], key=lambda x: x[0])
    odoo.execute("purchase.order.line", "write", [line_id], {"date_planned": DELAY_NEW_DATE})
    seller = supply["seller"]
    odoo.execute("product.supplierinfo", "write", [seller["id"]], {"delay": DELAY_NEW_LEAD})
    print(f"Buyer entered supplier notice: PO line {line_id} ({qty:g} x {DELAY_PART}) now "
          f"arrives {DELAY_NEW_DATE[:10]}; supplier lead time {seller['delay']} -> {DELAY_NEW_LEAD} days.")


# ---------------- simulated human entries in Odoo (other divisions) ----------------
def _product_id(odoo: OdooLike, code: str) -> int:
    return odoo.execute("product.product", "search", [["default_code", "=", code]], limit=1)[0]


def cmd_sales_order(odoo: OdooLike, args: argparse.Namespace) -> None:
    """Sales staff enter a large dealer order (confirmed) in Odoo."""
    partner = odoo.execute("res.partner", "search", [["name", "=", SPIKE_CUSTOMER]], limit=1)[0]
    when = args.as_of.strftime(TS)
    so = odoo.execute("sale.order", "create", {
        "partner_id": partner, "date_order": when,
        "order_line": [(0, 0, {"product_id": _product_id(odoo, SPIKE_PART),
                               "product_uom_qty": SPIKE_QTY})]})
    odoo.execute("sale.order", "write", [so], {"state": "sale", "date_order": when})
    print(f"Sales entered order {so}: {SPIKE_CUSTOMER} buys {SPIKE_QTY} x {SPIKE_PART} (confirmed).")


def _add_stock_in_memory(odoo: InMemoryOdoo, pid: int, loc: int, qty: float) -> None:
    """The stand-in does not book quants from moves; real Odoo 17 does it when the
    done receipt move is created (defect D10: doing both counted the receipt twice)."""
    quant = odoo.execute("stock.quant", "search_read", [["product_id", "=", pid], ["location_id", "=", loc]],
                         fields=["quantity"], limit=1)[0]
    odoo.execute("stock.quant", "write", [quant["id"]], {"quantity": quant["quantity"] + qty})


def _plan_line(odoo: OdooLike, code: str, state: str) -> dict[str, Any] | None:
    pos = odoo.execute("purchase.order", "search", [["state", "=", state], ["origin", "ilike", ORIGIN_PREFIX]])
    lines = odoo.execute("purchase.order.line", "search_read",
                         [["order_id", "in", pos], ["product_id", "=", _product_id(odoo, code)]],
                         fields=["order_id", "product_qty", "price_unit", "product_uom"], limit=1) if pos else []
    return lines[0] if lines else None


def cmd_receive(odoo: OdooLike, args: argparse.Namespace) -> None:
    """Procurement Manager confirms the wheel-set RFQ; the supplier delivers only 80%."""
    line = _plan_line(odoo, RECEIVE_PART, "draft")
    if line is None:
        print(f"No draft RFQ for {RECEIVE_PART} from the planning run.")
        return
    po, when = m2o_id(line["order_id"]), args.as_of.strftime(TS)
    odoo.execute("purchase.order", "write", [po], {"state": "purchase", "date_approve": when})
    odoo.execute("purchase.order.line", "write", [line["id"]], {"date_planned": when})
    qty = float(int(line["product_qty"] * RECEIVE_SHARE))
    wh = odoo.execute("stock.warehouse", "search_read", [], fields=["lot_stock_id"], limit=1)[0]
    stock_loc = m2o_id(wh["lot_stock_id"])
    supp_loc = odoo.execute("stock.location", "search", [["usage", "=", "supplier"]], limit=1)[0]
    pid = _product_id(odoo, RECEIVE_PART)
    vals = {"name": f"RCV {RECEIVE_PART}", "product_id": pid, "product_uom_qty": qty, "quantity": qty,
            "location_id": supp_loc, "location_dest_id": stock_loc, "state": "done", "date": when,
            "purchase_line_id": line["id"]}
    if isinstance(odoo, InMemoryOdoo):
        vals.update(location_usage="supplier", location_dest_usage="internal")
    else:
        vals["product_uom"] = m2o_id(line.get("product_uom"))
    odoo.execute("stock.move", "create", vals)
    if isinstance(odoo, InMemoryOdoo):
        _add_stock_in_memory(odoo, pid, stock_loc, qty)
    print(f"Procurement confirmed PO {po}; warehouse received {qty:g} of {line['product_qty']:g} "
          f"x {RECEIVE_PART}.")


def cmd_bill(odoo: OdooLike, args: argparse.Namespace) -> None:
    """The wheel supplier sends a bill for the full order at a higher price."""
    line = _plan_line(odoo, RECEIVE_PART, "purchase")
    if line is None:
        print(f"No confirmed PO for {RECEIVE_PART}; run receive first.")
        return
    po = odoo.execute("purchase.order", "read", [m2o_id(line["order_id"])], fields=["partner_id"])[0]
    price = round(line["price_unit"] * BILL_PRICE_UPLIFT, 2)
    bill = odoo.execute("account.move", "create", {
        "move_type": "in_invoice", "partner_id": m2o_id(po["partner_id"]),
        "invoice_date": args.as_of.strftime("%Y-%m-%d"), "ref": f"INV-{po['id']}",
        "invoice_line_ids": [(0, 0, {"product_id": _product_id(odoo, RECEIVE_PART),
                                     "quantity": line["product_qty"], "price_unit": price,
                                     "purchase_line_id": line["id"]})]})
    print(f"Supplier bill {bill} entered (draft): {line['product_qty']:g} x {RECEIVE_PART} at {price:g} "
          f"(PO price {line['price_unit']:g}).")


def cmd_events(odoo, store, settings, args) -> list[dict]:
    """Every division's detector, then the supplier-date events (the original flow)."""
    gw = gateway(odoo, store)
    for ev in sales.detect_sales_orders(gw, store, args.as_of):
        out = sales.handle_sale_order(gw, store, ev, args.as_of)
        print(f"  [Sales] {ev['event_id']} {ev['customer']}: {out['outcome']} cases={out['cases']}")
        for l in out["lines"]:
            if l.get("result") == "DEMAND_SPIKE":
                print(f"    {l['qty']:g} x {l['product_code']} = {l['share']:.0%} of forecast; line load "
                      f"{l['capacity']['load']:g}/{l['capacity']['capacity']:g}; short parts {l['short_parts']}")
    for ev in warehouse.detect_receipts(gw, store, args.as_of):
        out = warehouse.handle_receipt(gw, store, ev, args.as_of)
        print(f"  [Warehouse] {ev['event_id']} {ev['product_code']}: {out['outcome']} case={out['case_id']}"
              f" received {out.get('received', 0):g}/{out.get('ordered', 0):g}"
              + (f"; procurement re-check shortage {out['recheck']['shortage']:g} "
                 f"(supply case {out['supply_case']})" if out.get("recheck") else ""))
    for ev in finance.detect_bills(gw, store):
        out = finance.handle_bill(gw, store, ev)
        print(f"  [Finance] {ev['event_id']}: {out['outcome']} case={out['case_id']}")
        for l in out["lines"]:
            if l["issues"]:
                print(f"    {l['product']}: " + "; ".join(l["issues"]))
    return cmd_supplier_events(gw, store, settings, args)


def cmd_supplier_events(gw, store, settings, args) -> list[dict]:
    events = detect_po_changes(gw, store)
    print(f"Detected {len(events)} supplier change event(s).")
    results = []
    for ev in events:
        out = handle_event(gw, store, ev, args.as_of, explainer(settings, not args.no_ai))
        results.append(out)
        print(f"  {ev['event_id']}: {out['outcome']} case={out['case_id']}")
        if out.get("check"):
            c = out["check"]
            print(f"    available {c.available:g} vs required {c.required:g} -> shortage "
                  f"{c.shortage:g} ({c.severity}); excluded late incoming {c.excluded_incoming:g}")
    return results


def _try(store: Store, case_id: int, user: str, decision: str, note: str = "") -> None:
    try:
        case = decide(store, case_id, user, decision, note)
        print(f"  {user} {decision} case {case_id} -> {case['status']}")
    except PermissionError as exc:
        print(f"  {user} {decision} case {case_id} -> refused: {exc}")


def _case_of(store: Store, kind: str) -> int | None:
    row = store.one("SELECT id FROM exception_case WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,))
    return row["id"] if row else None


def print_kpis(odoo, store, args) -> None:
    for division, values in division_kpis(gateway(odoo, store), store, args.as_of).items():
        print(f"  {division:<12} " + "; ".join(f"{k}={v}" for k, v in values.items()))


def demo_sales(odoo, store, settings, args) -> None:
    print("\n=== 3. Sales -> Production: a dealer places a very large order ===")
    cmd_sales_order(odoo, args)
    cmd_events(odoo, store, settings, args)
    spike = _case_of(store, "DEMAND_SPIKE")
    if spike:
        _try(store, spike, "tsai.sales", "approve")          # Sales may not approve its own spike
        _try(store, spike, "wang.planner", "approve", "Accept: Saturday overtime shifts in December")


def demo_procurement(odoo, store, settings, args) -> int | None:
    print("\n=== 4. Procurement: supplier delay notice (Week 10 exception) ===")
    cmd_supplier_delay(odoo, store)
    results = cmd_supplier_events(gateway(odoo, store), store, settings, args)
    case_id = next((r["case_id"] for r in results if r["case_id"]), None)
    if case_id is None:
        return None
    case = store.one("SELECT ai_note, evidence_json FROM exception_case WHERE id=?", (case_id,))
    work = json.loads(case["evidence_json"]).get("affected_work", {})
    print(f"  Production impact: parents {work.get('parents')}, open work orders "
          f"{[(w['product'], w['qty']) for w in work.get('open_work_orders', [])]}")
    print(f"\nAI note (advice only):\n{case['ai_note'] or '(no AI note: AI off or unavailable)'}")
    ev = json.loads(case["evidence_json"])["event"]
    print("  replay of the same event:", handle_event(gateway(odoo, store), store, ev, args.as_of)["outcome"])
    _try(store, case_id, "lin.buyer", "approve")
    _try(store, case_id, "chen.manager", "approve", "Approve emergency RFQ for cells")
    return case_id


def demo_finance_key(odoo, store, args, case_id: int) -> None:
    print("\n=== 5. Procurement -> Finance: second key for the budget ===")
    out = execute_approved(gateway(odoo, store), store, case_id, args.as_of)
    print("  execute:", out)
    if out["outcome"] == "WAITING_FINANCE":
        _try(store, out["budget_case"], "chen.manager", "approve")      # cannot approve own spend
        _try(store, out["budget_case"], "huang.finance", "approve", "Approved: cells protect both lines")
        out = execute_approved(gateway(odoo, store), store, case_id, args.as_of)
        print("  execute again:", out)
    if out.get("storage_case"):
        print(f"  -> Warehouse told: storage case {out['storage_case']} (cell room limit)")
        _try(store, out["storage_case"], "lee.warehouse", "approve", "Stagger delivery in two lots")


def demo_warehouse_finance(odoo, store, settings, args) -> None:
    print("\n=== 6. Warehouse: short delivery, Procurement re-check ===")
    cmd_receive(odoo, args)
    cmd_events(odoo, store, settings, args)
    short = _case_of(store, "SHORT_RECEIPT")
    if short:
        _try(store, short, "lee.warehouse", "approve", "Accept partial; backorder stays open")
    print("\n=== 7. Finance: 3-way match on the supplier bill ===")
    cmd_bill(odoo, args)
    cmd_events(odoo, store, settings, args)
    match = _case_of(store, "MATCH_EXCEPTION")
    if match:
        _try(store, match, "huang.finance", "reject", "Hold payment; ask supplier for a corrected bill")


def run_demo(odoo, store, settings, args) -> None:
    print("=== 1. Seed Odoo with 36 months of Aerobike history ===")
    cmd_seed(odoo, args)
    print("\n=== 2. Monthly planning run: forecast, capacity, SS/ROP, netting, agent drafts ===")
    cmd_plan(odoo, store, settings, args)
    detect_po_changes(gateway(odoo, store), store)          # baseline of open PO dates
    demo_sales(odoo, store, settings, args)
    case_id = demo_procurement(odoo, store, settings, args)
    if case_id is not None:
        demo_finance_key(odoo, store, args, case_id)
    demo_warehouse_finance(odoo, store, settings, args)
    print("\n=== 8. KPIs per division ===")
    print_kpis(odoo, store, args)
    print("\n=== 9. Cases ===")
    print_cases(store)
    counts = store.rows("SELECT event, COUNT(*) n FROM audit_log GROUP BY event ORDER BY event")
    print("\nAudit log entries by event:\n" + table(counts, ["event", "n"]))


# ---------------------------------------------------------------- Week 14 security

def _staff_password() -> str:
    return odoo_roles.validate_password(os.getenv("AEROBIKE_STAFF_PASSWORD"))


def cmd_seed_users(odoo: OdooLike) -> None:
    """Create one Odoo login per role with least-privilege groups (admin only)."""
    rows = odoo_roles.seed_users(odoo, _staff_password())
    print(table(rows, ["login", "department", "role", "odoo_groups", "action"]))
    print("Odoo two-step PO approval: on (every PO by staff or bot waits for a Purchase Manager).")
    print("Purchasing: vendor bills read-only (create/edit/delete removed).")
    print("Password: AEROBIKE_STAFF_PASSWORD from the environment (not printed).")


def cmd_security_check(odoo: OdooLike, store: Store, settings: Settings) -> int:
    """Log in as each role and try allowed and forbidden actions; Odoo must refuse."""
    login_as = odoo_roles.json_rpc_login(settings.odoo_url, settings.odoo_db, _staff_password())
    rows = odoo_roles.run_checks(odoo, login_as)
    for r in rows:
        store.audit("security-check", "ACCESS_CHECK",
                    {k: r[k] for k in ("login", "action", "expected", "outcome", "pass")})
    shown = [{**r, "result": "PASS" if r["pass"] else "FAIL"} for r in rows]
    print(table(shown, ["login", "action", "expected", "outcome", "result", "detail"]))
    passed = sum(r["pass"] for r in rows)
    print(f"\n{passed} / {len(rows)} checks behave as the permission matrix says.")
    return 0 if passed == len(rows) else 1


def _approver_password(login: str) -> str:
    """Env var for scripted demos, else a hidden prompt. Never echoed or stored."""
    return os.getenv("AEROBIKE_APPROVER_PASSWORD") or getpass.getpass(f"Odoo password for {login}: ")


def cmd_decide(store: Store, settings: Settings, args: argparse.Namespace,
               password_for: Callable[[str], str] = _approver_password,
               connect: Callable[..., OdooLike] = JsonRpcOdoo) -> dict:
    """Record a human decision. On the real backend the approver logs in to Odoo first."""
    if settings.backend != "odoo":
        print("NOTE: in-memory backend, the user name is not authenticated (demo only).")
        return decide(store, args.case_id, args.user, args.decision, args.note, args.version)
    try:
        who = identity.authenticate(settings.odoo_url, settings.odoo_db, args.user,
                                    password_for(args.user), connect=connect)
    except identity.AuthenticationError as exc:
        store.audit(args.user, "AUTH_FAILED", {"decision": args.decision, "reason": str(exc)},
                    args.case_id)
        raise
    if who.role is None:
        store.audit(args.user, "UNAUTHORIZED_ATTEMPT", {"decision": args.decision,
                    "reason": who.refusal, "auth": "odoo-login"}, args.case_id)
        raise PermissionError(f"{args.user}: {who.refusal}")
    print(f"authenticated {who.login} (Odoo uid {who.uid}) as {who.role}", flush=True)
    return decide(store, args.case_id, args.user, args.decision, args.note, args.version,
                  role=who.role, auth="odoo-login")


def cmd_watch(store: Store, settings: Settings, args: argparse.Namespace) -> list:
    """Scheduler loop. The Odoo connection is opened lazily and reopened after a failure."""
    held: dict[str, OdooLike] = {}

    def odoo() -> OdooLike:
        if "odoo" not in held:
            held["odoo"] = connect(settings)
            if settings.backend != "odoo":        # stand-in has no data of its own
                load(held["odoo"], generate(args.seed))
        return held["odoo"]

    def guarded(fn: Callable[[OdooLike], Any]) -> Callable[[], Any]:
        def run() -> Any:
            try:
                return fn(odoo())
            except Exception:
                held.clear()                      # reconnect on the next tick
                raise
        return run

    def report(n: int, r: scheduler.TickResult) -> None:
        plan = f"plan {r.plan_status}" if r.planned else "plan already done this month"
        print(f"[tick {n} {datetime.now():%H:%M:%S}] {plan}; supplier events {r.events}"
              + (f"; ERROR {r.error}" if r.error else ""), flush=True)

    print(f"Scheduler started: every {args.interval:g} s"
          + (f", {args.cycles} tick(s)" if args.cycles else ", until stopped") + ".", flush=True)
    return scheduler.watch(
        store, (lambda: datetime.now()) if args.now else (lambda: args.as_of),
        guarded(lambda o: cmd_plan(o, store, settings, args)),
        guarded(lambda o: cmd_events(o, store, settings, args)),
        args.interval, args.cycles, report=report)


def cmd_replay(args: argparse.Namespace) -> dict:
    """What-if replay of the static and the dynamic reorder rule (no Odoo, no writes)."""
    models = dict(fc.MODELS)
    if args.no_prophet:
        models.pop("prophet")
    out = replay.compare(generate(args.seed), models)
    rows = []
    for code in out["static"]["parts"]:
        s, d = out["static"]["parts"][code], out["dynamic"]["parts"][code]
        rows.append({"part": code, "stockout days static": s["stockout_days"],
                     "dynamic": d["stockout_days"], "fill rate static": f"{s['fill_rate']:.1%}",
                     "fill dynamic": f"{d['fill_rate']:.1%}", "avg stock static": s["avg_on_hand"],
                     "avg dynamic": d["avg_on_hand"]})
    print(f"Replay {out['window'][0]} .. {out['window'][1]} (same demand, same lead-time draws)")
    print(table(rows, list(rows[0])))
    for k in ("static", "static_peak", "dynamic"):
        print(f"{k:11s} avg inventory value NT${out[k]['avg_inventory_value_twd']:,}; bikes lost "
              f"(lower bound) {out[k]['bikes_lost_lower_bound']:,}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        print(f"saved {args.out}")
    return out


def _common(s: argparse.ArgumentParser) -> argparse.ArgumentParser:
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--agent", choices=["gemini", "scripted", "none"], default="gemini")
    s.add_argument("--no-prophet", action="store_true", help="baselines only (fast)")
    s.add_argument("--no-ai", action="store_true", help="skip the Gemini explanation")
    return s


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aerobike")
    p.add_argument("--as-of", type=datetime.fromisoformat, default=AS_OF,
                   help="planning date (default: day after the synthetic history ends)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("seed", "plan", "demo", "events", "supplier-delay", "sales-order", "receive",
                 "bill", "kpi", "cases", "audit"):
        _common(sub.add_parser(name))
    w = _common(sub.add_parser("watch", help="scheduler: monthly plan + all detectors"))
    w.add_argument("--interval", type=float, default=60.0, help="seconds between ticks")
    w.add_argument("--cycles", type=int, default=None, help="stop after N ticks (default: never)")
    w.add_argument("--now", action="store_true", help="use the clock instead of --as-of")
    r = _common(sub.add_parser("replay", help="what-if: static vs dynamic reorder rule"))
    r.add_argument("--out", default=None, help="write the full result as JSON")
    d = sub.add_parser("decide")
    d.add_argument("case_id", type=int)
    d.add_argument("--user", required=True)
    d.add_argument("--decision", required=True, choices=["approve", "reject", "request_info",
                                                         "verified", "close"])
    d.add_argument("--note", default="")
    d.add_argument("--version", type=int, default=None)
    a = sub.add_parser("act")
    a.add_argument("case_id", type=int)
    sub.add_parser("seed-users", help="Week 14: Odoo logins per role (run as admin)")
    sub.add_parser("security-check", help="Week 14: prove Odoo refuses forbidden actions")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = parser().parse_args(argv)
    settings = load_settings()
    if args.cmd == "replay":                      # offline what-if: needs neither Odoo nor the store
        cmd_replay(args)
        return 0
    store = Store(settings.store_path)
    if args.cmd == "watch":
        try:
            cmd_watch(store, settings, args)
        except KeyboardInterrupt:
            print("Scheduler stopped.")
        return 0
    odoo = connect(settings)
    try:
        if args.cmd == "seed":
            cmd_seed(odoo, args)
        elif args.cmd == "plan":
            cmd_plan(odoo, store, settings, args)
        elif args.cmd == "demo":
            run_demo(odoo, store, settings, args)
        elif args.cmd == "supplier-delay":
            cmd_supplier_delay(odoo, store)
        elif args.cmd == "events":
            cmd_events(odoo, store, settings, args)
        elif args.cmd == "sales-order":
            cmd_sales_order(odoo, args)
        elif args.cmd == "receive":
            cmd_receive(odoo, args)
        elif args.cmd == "bill":
            cmd_bill(odoo, args)
        elif args.cmd == "kpi":
            print_kpis(odoo, store, args)
        elif args.cmd == "cases":
            print_cases(store)
        elif args.cmd == "audit":
            rows = store.rows("SELECT id, at, actor, event, case_id, detail_json FROM audit_log ORDER BY id")
            print(table(rows, ["id", "at", "actor", "event", "case_id", "detail_json"]))
        elif args.cmd == "decide":
            case = cmd_decide(store, settings, args)
            print(f"case {case['id']} -> {case['status']} (version {case['version']})")
        elif args.cmd == "act":
            print(execute_approved(gateway(odoo, store), store, args.case_id, args.as_of))
        elif args.cmd == "seed-users":
            cmd_seed_users(odoo)
        elif args.cmd == "security-check":
            return cmd_security_check(odoo, store, settings)
    except (PermissionError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
