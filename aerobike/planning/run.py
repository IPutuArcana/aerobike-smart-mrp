"""Monthly planning cycle, steps 1 to 4 of the proposal (all deterministic Python).

1 Ingest snapshot -> quality gate      3 Lead time, SS, ROP, Target, change control
2 Forecast finished goods, explode BOM 4 Net stock against ROP -> requirements
Step 5 (draft orders) is done by the agent in aerobike/agent, using these results.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from aerobike.config import ORIGIN_PREFIX, PARAM_CHANGE_LIMIT
from aerobike.divisions.production import capacity_check
from aerobike.divisions.storage import cap_target
from aerobike.exceptions.cases import open_case
from aerobike.governance.quality import QualityReport, check_snapshot
from aerobike.governance.store import Store, utc_now
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.bom import explode
from aerobike.planning.forecast import STATUS_OK, ForecastResult, forecast_item
from aerobike.planning.ingest import Snapshot, lead_time_stats, take_snapshot
from aerobike.planning.inventory import CRITICAL, ItemParams, NetResult, item_params, net_requirement

log = logging.getLogger(__name__)
ACTOR = "aerobike.bot"


@dataclass(frozen=True)
class PlannedItem:
    code: str
    kind: str
    params: ItemParams
    net: NetResult
    param_status: str            # APPLIED / PENDING_REVIEW / KEPT_PREVIOUS
    sources: dict


@dataclass
class PlanResult:
    run_id: str
    status: str
    snapshot: Snapshot
    quality: QualityReport
    forecasts: dict[str, ForecastResult] = field(default_factory=dict)
    items: dict[str, PlannedItem] = field(default_factory=dict)
    capacity: dict | None = None      # Production: assembly load vs capacity this month

    @property
    def requirements(self) -> list[PlannedItem]:
        return [p for p in self.items.values() if p.net.order_qty > 0]


def new_run_id(as_of: datetime) -> str:
    return f"{ORIGIN_PREFIX}-{as_of:%Y%m%d}-{uuid.uuid4().hex[:6]}"


def run_planning(gw: OdooGateway, store: Store, as_of: datetime,
                 models: dict | None = None, apply_params: bool = True) -> PlanResult:
    snap = take_snapshot(gw, as_of)
    report = check_snapshot(snap, gw)
    run_id = new_run_id(as_of)
    store.conn.execute(
        "INSERT INTO plan_run(run_id, as_of, data_snapshot_at, status, params_json, created_at) "
        "VALUES (?,?,?,?,?,?)", (run_id, as_of.isoformat(), snap.snapshot_at, "RUNNING",
                                 json.dumps({"apply_params": apply_params}), utc_now()))
    store.audit(ACTOR, "QUALITY_REPORT", {"run_id": run_id, **report.as_dict()})
    result = PlanResult(run_id=run_id, status="RUNNING", snapshot=snap, quality=report)
    if not report.ok:
        return _finish(store, result, "BLOCKED")
    for code in sorted(snap.demand):
        if code in {r.parent for r in snap.bom}:
            result.forecasts[code] = forecast_item(code, snap.demand[code], models)
    _check_capacity(store, result)
    keep_previous = any(f.status != STATUS_OK for f in result.forecasts.values())
    exploded = explode({c: f.forecast for c, f in result.forecasts.items()},
                       {c: f.sigma for c, f in result.forecasts.items()}, snap.bom)
    for code in sorted(exploded):
        _plan_item(gw, store, result, code, exploded[code], keep_previous, apply_params)
    for code, reason in report.item_blocks.items():
        open_case(store, f"DATA:{code}:{as_of:%Y-%m-%d}", "DATA_QUALITY", code, "Warning",
                  "NEEDS_VERIFICATION", 0.0, {"run_id": run_id, "reason": reason}, ACTOR)
    return _finish(store, result, "DONE")


def _check_capacity(store: Store, result: PlanResult) -> None:
    """Production: can the shared assembly line build the forecast bikes this month?"""
    bikes = {c: f.forecast for c, f in result.forecasts.items()}
    cap = capacity_check(bikes)
    result.capacity = cap.as_dict()
    store.audit(ACTOR, "CAPACITY_CHECK", {"run_id": result.run_id, **cap.as_dict()})
    if cap.over:
        open_case(store, f"CAPACITY:{result.snapshot.as_of:%Y-%m}", "CAPACITY", "ASSEMBLY-LINE",
                  "Warning", "READY_FOR_REVIEW", cap.over_by,
                  {"run_id": result.run_id, "forecast": bikes, **cap.as_dict(),
                   "ask": "plan overtime, build ahead last month, or cut the plan"}, ACTOR)


def _plan_item(gw: OdooGateway, store: Store, result: PlanResult, code: str,
               demand_sigma: tuple[float, float], keep_previous: bool, apply_params: bool) -> None:
    snap = result.snapshot
    if code in result.quality.item_blocks or code not in snap.items:
        return
    item = snap.items[code]
    lead, lead_sd, lead_pos = lead_time_stats(item, snap.lead_samples.get(code, []), snap.as_of)
    params = item_params(code, demand_sigma[0], demand_sigma[1], lead, lead_sd)
    params, storage_cap = cap_target(params)          # Warehouse: room limit for cells
    op = snap.orderpoints.get(code)
    status = "APPLIED"
    if keep_previous and op:
        params = ItemParams(**{**params.__dict__, "rop": op["product_min_qty"],
                               "target": max(op["product_max_qty"], op["product_min_qty"])})
        status = "KEPT_PREVIOUS"
    elif op and op["product_min_qty"] and \
            abs(params.rop - op["product_min_qty"]) / op["product_min_qty"] > PARAM_CHANGE_LIMIT:
        status = "PENDING_REVIEW"
        open_case(store, f"PARAM:{code}:{snap.as_of:%Y-%m-%d}", "PARAM_JUMP", code, "Info",
                  "READY_FOR_REVIEW", 0.0, {"run_id": result.run_id, "old_min": op["product_min_qty"],
                                            "new_rop": params.rop}, ACTOR)
    elif apply_params:
        gw.set_orderpoint(op["id"] if op else None, {"product_min_qty": params.rop,
                                                     "product_max_qty": params.target})
    on_hand, reserved = snap.stock[code]
    incoming = snap.incoming.get(code, [])
    net = net_requirement(params, on_hand, reserved, sum(i.qty_open for i in incoming), item.min_qty)
    fc = result.forecasts.get(code)
    sources = {"sale_line_ids": snap.demand_sources.get(code, [])[-12:],
               "sale_line_count": len(snap.demand_sources.get(code, [])),
               "lead_po_ids": lead_pos, "incoming_po_ids": [i.po_id for i in incoming],
               "forecast_model": fc.model if fc else "exploded from parent forecast",
               "snapshot_at": snap.snapshot_at, "storage_cap": storage_cap}
    planned = PlannedItem(code, item.kind, params, net, status, sources)
    result.items[code] = planned
    store.conn.execute(
        "INSERT INTO item_plan VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (result.run_id, code, item.kind, params.monthly_demand, demand_sigma[1], params.lead_days,
         params.sigma_lead, params.safety_stock, params.rop, params.target, on_hand, reserved,
         net.incoming, net.order_qty, net.severity, sources["forecast_model"], status,
         json.dumps(sources)))
    if net.severity == CRITICAL:
        open_case(store, f"SHORTAGE:{code}:{snap.as_of:%Y-%m-%d}", "PLANNED_SHORTAGE", code,
                  "Critical", "READY_FOR_REVIEW", max(0.0, params.rop - net.available),
                  {"run_id": result.run_id, "available": net.available, "rop": params.rop,
                   "d": round(params.d, 2), "lead_days": params.lead_days}, ACTOR)


def _finish(store: Store, result: PlanResult, status: str) -> PlanResult:
    store.conn.execute("UPDATE plan_run SET status=? WHERE run_id=?", (status, result.run_id))
    store.audit(ACTOR, f"PLAN_RUN_{status}", {"run_id": result.run_id,
                                                    "items": len(result.items),
                                                    "requirements": len(result.requirements)})
    result.status = status
    return result
