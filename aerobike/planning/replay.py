"""What-if replay: the old static reorder rule versus the monthly dynamic rule.

Promised on proposal slide 12: "replay the test months with static ROP and dynamic
ROP; compare stockout days and average inventory". This is an offline simulation on
the seeded synthetic history, not a run against Odoo, so it never writes anything.

Both policies see exactly the same world:
  * daily use of each bought part = that month's actual bike sales exploded through
    the BOM, spread evenly over the days of the month
  * when inventory position (on hand + on order) falls below the reorder point, an
    order goes out for max(target - position, MOQ); Odoo's min/max rule does the same
  * the lead time of each order is drawn from the supplier's distribution with a seed
    fixed per (part, order day), so both policies get the same delivery luck; the cell
    supplier slips from about 30 to about 40 days from September 2026
  * demand that cannot be met from stock is lost, not carried forward
Static   = the min/max set a year ago (generator.STATIC_ORDERPOINTS), never changed.
Peak     = a static min/max re-tuned with hindsight to the highest monthly dynamic values.
Dynamic  = on the 1st of each month: forecast (models chosen by backtest), BOM explosion,
           lead time from the last 12 months of receipts, SS/ROP/Target, storage cap.
"""

from __future__ import annotations

import calendar
import random
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable

from aerobike.catalog import BOM, BUY, FINISHED_GOODS, PRODUCTS, supplier_by_name
from aerobike.data.generator import (DISRUPTED_LEAD, DISRUPTED_PART, DISRUPTION_FROM, FMT,
                                     STATIC_ORDERPOINTS, Dataset, component_need, months)
from aerobike.divisions.storage import cap_target
from aerobike.planning.bom import explode
from aerobike.planning.forecast import add_months, forecast_item
from aerobike.planning.ingest import LEAD_WINDOW_MONTHS
from aerobike.planning.inventory import item_params

REPLAY_MONTHS = 12                       # Dec 2025 .. Nov 2026: one full season
PER_BIKE = {"LI-CELL-21700": 40.0}       # parts per bike; every other bought part is 1
SHOWN_RULES = ("LI-CELL-21700", "WHL-SET")
Policy = Callable[[str, date], tuple[float, float]]     # (part, month) -> (ROP, target)


@dataclass
class PartResult:
    code: str
    demand: float = 0.0
    unmet: float = 0.0
    stockout_days: int = 0
    on_hand_sum: float = 0.0
    orders: int = 0
    days: int = 0
    daily_on_hand: list[float] = field(default_factory=list)
    monthly_stockout_days: dict[str, int] = field(default_factory=dict)

    @property
    def fill_rate(self) -> float:
        return 1.0 - self.unmet / self.demand if self.demand else 1.0

    @property
    def avg_on_hand(self) -> float:
        return self.on_hand_sum / self.days if self.days else 0.0


def bought_parts() -> list:
    return [p for p in PRODUCTS if p.kind == BUY]


def monthly_fg_sales(data: Dataset) -> dict[date, dict[str, float]]:
    out: dict[date, dict[str, float]] = {}
    for row in data.sales:
        when = datetime.strptime(row["date"], FMT)
        month = date(when.year, when.month, 1)
        out.setdefault(month, {c: 0.0 for c in FINISHED_GOODS})
        out[month][row["code"]] += row["qty"]
    return out


def lead_time_draw(code: str, day: date) -> float:
    """Same draw for both policies: the seed is the part and the order day."""
    sup = supplier_by_name()[next(p.supplier for p in PRODUCTS if p.code == code)]
    mean, sd = sup.lead_mean_days, sup.lead_sd_days
    if code == DISRUPTED_PART and day >= DISRUPTION_FROM:
        mean, sd = DISRUPTED_LEAD
    return max(1.0, round(random.Random(f"{code}:{day.isoformat()}").gauss(mean, sd)))


def static_policy(code: str, month: date) -> tuple[float, float]:
    return STATIC_ORDERPOINTS[code]


def lead_stats(data: Dataset, code: str, as_of: date) -> tuple[float, float]:
    """Mean and sd of lead time from receipts known on `as_of` (same window as the system)."""
    days = []
    for po in data.purchases:
        if po["code"] != code or not po["received"]:
            continue
        received = datetime.strptime(po["received"], FMT).date()
        if received < as_of and (as_of - received).days <= LEAD_WINDOW_MONTHS * 31:
            days.append((received - datetime.strptime(po["approved"], FMT).date()).days)
    if len(days) < 2:
        raise ValueError(f"{code}: fewer than 2 receipts before {as_of}")
    return statistics.mean(days), statistics.stdev(days)


def dynamic_policy(data: Dataset, models: dict | None = None) -> Policy:
    """Recompute SS / ROP / Target on the 1st of each month from data known that day."""
    sales = monthly_fg_sales(data)
    cache: dict[date, dict[str, tuple[float, float]]] = {}

    def params_for(month: date) -> dict[str, tuple[float, float]]:
        history = [m for m in months() if m < month]
        fcs = {c: forecast_item(c, [(m, sales[m][c]) for m in history], models)
               for c in FINISHED_GOODS}
        exploded = explode({c: f.forecast for c, f in fcs.items()},
                           {c: f.sigma for c, f in fcs.items()}, BOM)
        out = {}
        for part in bought_parts():
            lead, lead_sd = lead_stats(data, part.code, month)
            p, _ = cap_target(item_params(part.code, *exploded[part.code], lead, lead_sd))
            out[part.code] = (p.rop, p.target)
        return out

    def policy(code: str, month: date) -> tuple[float, float]:
        if month not in cache:
            cache[month] = params_for(month)
        return cache[month][code]
    return policy


def _step_day(res: PartResult, part, day: date, month: date, use: float, policy: Policy,
              stock: dict[str, float], pipeline: dict[str, list[tuple[date, float]]]) -> None:
    code = part.code
    stock[code] += sum(q for d, q in pipeline[code] if d <= day)
    pipeline[code] = [(d, q) for d, q in pipeline[code] if d > day]
    short = max(0.0, use - stock[code])
    stock[code] = max(0.0, stock[code] - use)
    res.demand += use
    res.unmet += short
    if short > 1e-9:
        res.stockout_days += 1
        key = f"{month:%Y-%m}"
        res.monthly_stockout_days[key] = res.monthly_stockout_days.get(key, 0) + 1
    rop, target = policy(code, month)
    position = stock[code] + sum(q for _, q in pipeline[code])
    if position < rop:
        qty = max(target - position, part.min_qty)
        pipeline[code].append((day + timedelta(days=lead_time_draw(code, day)), qty))
        res.orders += 1
    res.on_hand_sum += stock[code]
    res.days += 1
    res.daily_on_hand.append(round(stock[code], 1))


def simulate(data: Dataset, policy: Policy, start: date, n_months: int = REPLAY_MONTHS,
             opening: dict[str, float] | None = None) -> dict[str, PartResult]:
    """Day-by-day stock of every bought part under one reorder policy."""
    sales = monthly_fg_sales(data)
    parts = {p.code: p for p in bought_parts()}
    stock = {c: (opening or {}).get(c, STATIC_ORDERPOINTS[c][1]) for c in parts}
    pipeline: dict[str, list[tuple[date, float]]] = {c: [] for c in parts}
    results = {c: PartResult(c) for c in parts}
    for i in range(n_months):
        month = add_months(start, i)
        n_days = calendar.monthrange(month.year, month.month)[1]
        need = component_need({c: int(sales[month][c]) for c in FINISHED_GOODS})
        for k in range(n_days):
            day = month + timedelta(days=k)
            for code, part in parts.items():
                _step_day(results[code], part, day, month, need.get(code, 0.0) / n_days,
                          policy, stock, pipeline)
    return results


def summary(results: dict[str, PartResult]) -> dict:
    cost = {p.code: p.cost for p in bought_parts()}
    parts = {c: {"stockout_days": r.stockout_days, "unmet_units": round(r.unmet),
                 "fill_rate": round(r.fill_rate, 4), "avg_on_hand": round(r.avg_on_hand),
                 "avg_value_twd": round(r.avg_on_hand * cost[c]), "orders": r.orders,
                 "bikes_lost": round(r.unmet / PER_BIKE.get(c, 1.0)),
                 "monthly_stockout_days": r.monthly_stockout_days}
             for c, r in results.items()}
    return {"parts": parts,
            "avg_inventory_value_twd": sum(p["avg_value_twd"] for p in parts.values()),
            "max_part_stockout_days": max((r.stockout_days for r in results.values()), default=0),
            "bikes_lost_lower_bound": max((p["bikes_lost"] for p in parts.values()), default=0)}


def peak_policy(dynamic_rule: Policy, window: list[date]) -> Policy:
    """A static rule re-tuned with hindsight: the highest monthly ROP and target, all year.

    This is the fair static rival: it is not out of date, it just cannot move. It uses
    the dynamic rule's own numbers, so it knows the future peak, which no real planner does.
    """
    best = {p.code: (max(dynamic_rule(p.code, m)[0] for m in window),
                     max(dynamic_rule(p.code, m)[1] for m in window)) for p in bought_parts()}
    return lambda code, month: best[code]


def compare(data: Dataset, models: dict | None = None, start: date | None = None) -> dict:
    """Run both policies over the same months and return the side-by-side summary."""
    start = start or add_months(months()[-1], 1 - REPLAY_MONTHS)
    static = simulate(data, static_policy, start)
    dynamic_rule = dynamic_policy(data, models)
    dynamic = simulate(data, dynamic_rule, start)
    window = [add_months(start, i) for i in range(REPLAY_MONTHS)]
    peak = peak_policy(dynamic_rule, window)
    static_peak = simulate(data, peak, start)
    return {"window": [f"{window[0]:%Y-%m}", f"{window[-1]:%Y-%m}"],
            "static": summary(static), "dynamic": summary(dynamic),
            "static_peak": summary(static_peak),
            "static_rules": {c: STATIC_ORDERPOINTS[c] for c in SHOWN_RULES},
            "dynamic_rules": {f"{m:%Y-%m}": {c: dynamic_rule(c, m) for c in SHOWN_RULES}
                              for m in window},
            "cells_daily": {"static": static["LI-CELL-21700"].daily_on_hand,
                            "dynamic": dynamic["LI-CELL-21700"].daily_on_hand}}
