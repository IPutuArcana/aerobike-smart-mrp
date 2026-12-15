"""Seeded synthetic history for Aerobike (36 months, Dec 2023 to Nov 2026).

What is built in on purpose, so the system has something real to find:
  * summer riding season, about 1% growth per month, noise, two promotions a year
  * normal supplier lead-time variation per supplier
  * a supply disruption: lithium cell lead time rises from about 30 to about 40
    days from September 2026 (Brandon's Week 10 scenario)
  * opening stock that leaves some items above and some below their reorder point
The model can only learn what is built in here: results prove the pipeline works,
not real-world accuracy (proposal slide 7).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from aerobike.catalog import (BASE_MONTHLY_DEMAND, BOM, BUY, FINISHED_GOODS, PRODUCTS,
                              SEASONALITY, supplier_by_name)
from aerobike.planning.forecast import add_months

AS_OF = datetime(2026, 12, 1, 8, 0, 0)
FIRST_MONTH = date(2023, 12, 1)
N_MONTHS = 36
DISRUPTION_FROM = date(2026, 9, 1)
DISRUPTED_PART = "LI-CELL-21700"
DISRUPTED_LEAD = (40.0, 4.0)
CUSTOMERS = ("Taipei Cycle Hub", "Kaohsiung Ride Center", "Taichung E-Mobility",
             "Aerobike Online Store")
FMT = "%Y-%m-%d %H:%M:%S"

OPENING_STOCK: dict[str, tuple[float, float]] = {      # code: (on hand, reserved)
    "AB-CITY": (30, 5), "AB-TRAIL": (45, 0), "BAT-PACK-36V": (25, 0),
    "LI-CELL-21700": (9000, 0), "BMS-10S": (420, 0), "CTRL-36V": (150, 0),
    "MOT-HUB-250": (260, 0), "MOT-MID-500": (60, 0), "FRM-CITY": (140, 0),
    "FRM-TRAIL": (70, 0), "WHL-SET": (85, 0),
}
STATIC_ORDERPOINTS: dict[str, tuple[float, float]] = {  # code: (min, max) set a year ago
    "AB-CITY": (40, 120), "AB-TRAIL": (25, 80), "BAT-PACK-36V": (60, 200),
    "LI-CELL-21700": (12000, 24000), "BMS-10S": (150, 400), "CTRL-36V": (150, 400),
    "MOT-HUB-250": (120, 300), "MOT-MID-500": (80, 200), "FRM-CITY": (80, 200),
    "FRM-TRAIL": (50, 120), "WHL-SET": (120, 300),
}
PRODUCE_DELAY_DAYS: dict[str, float] = {"AB-CITY": 5, "AB-TRAIL": 6, "BAT-PACK-36V": 3}


@dataclass(frozen=True)
class Dataset:
    as_of: datetime
    sales: tuple[dict, ...]       # one row per sale order line
    purchases: tuple[dict, ...]   # one row per purchase order (single line)
    stock: dict[str, tuple[float, float]]
    orderpoints: dict[str, tuple[float, float]]


def months() -> list[date]:
    return [add_months(FIRST_MONTH, i) for i in range(N_MONTHS)]


def monthly_demand(rng: random.Random) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {code: [] for code in FINISHED_GOODS}
    promos = {(y, m) for y in range(2023, 2027) for m in rng.sample(range(1, 13), 2)}
    for i, month in enumerate(months()):
        for code in FINISHED_GOODS:
            level = BASE_MONTHLY_DEMAND[code] * SEASONALITY[month.month - 1] * 1.01 ** i
            promo = 1.15 if (month.year, month.month) in promos else 1.0
            noise = 1 + rng.gauss(0, 0.07)
            out[code].append(max(0, round(level * promo * noise)))
    return out


def split_orders(rng: random.Random, month: date, code: str, total: int) -> list[dict]:
    weights = [rng.uniform(0.5, 1.5) for _ in range(4)]
    parts = [math.floor(total * w / sum(weights)) for w in weights]
    parts[0] += total - sum(parts)
    rows = []
    for k, qty in enumerate(parts):
        if qty <= 0:
            continue
        when = datetime(month.year, month.month, 3 + 7 * k, 10, 0, 0)
        rows.append({"code": code, "date": when.strftime(FMT), "qty": qty,
                     "customer": CUSTOMERS[(k + len(code)) % len(CUSTOMERS)]})
    return rows


def component_need(fg_month: dict[str, int]) -> dict[str, float]:
    """Gross component quantity for one month of finished-goods sales."""
    need: dict[str, float] = dict(fg_month)
    for parent in ("AB-CITY", "AB-TRAIL", "BAT-PACK-36V"):
        for line in BOM:
            if line.parent == parent:
                need[line.child] = need.get(line.child, 0) + need.get(parent, 0) * line.qty
    return need


def purchase_history(rng: random.Random, demand: dict[str, list[int]]) -> list[dict]:
    suppliers = supplier_by_name()
    rows = []
    for i, month in enumerate(months()):
        need = component_need({c: demand[c][i] for c in FINISHED_GOODS})
        for product in [p for p in PRODUCTS if p.kind == BUY]:
            sup = suppliers[product.supplier]
            mean, sd = sup.lead_mean_days, sup.lead_sd_days
            if product.code == DISRUPTED_PART and month >= DISRUPTION_FROM:
                mean, sd = DISRUPTED_LEAD
            approved = datetime(month.year, month.month, 3, 9, 0, 0)
            lead = max(1.0, round(rng.gauss(mean, sd)))
            received = approved + timedelta(days=lead)
            qty = max(product.min_qty, math.ceil(need.get(product.code, 0)))
            rows.append({
                "code": product.code, "supplier": product.supplier, "qty": qty,
                "price": product.cost, "approved": approved.strftime(FMT),
                "planned": (approved + timedelta(days=sup.lead_mean_days)).strftime(FMT),
                "received": received.strftime(FMT) if received <= AS_OF else None,
            })
    return rows


def generate(seed: int = 42) -> Dataset:
    rng = random.Random(seed)
    demand = monthly_demand(rng)
    sales = [row for i, month in enumerate(months()) for code in FINISHED_GOODS
             for row in split_orders(rng, month, code, demand[code][i])]
    return Dataset(as_of=AS_OF, sales=tuple(sales),
                   purchases=tuple(purchase_history(rng, demand)),
                   stock=dict(OPENING_STOCK), orderpoints=dict(STATIC_ORDERPOINTS))
