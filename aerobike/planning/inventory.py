"""Safety stock, reorder point, order-up-to target and netting.

    SS     = Z x sqrt(L x sigma_d^2 + d^2 x sigma_LT^2)
    ROP    = d x L + SS
    Target = ROP + D_next          (order-up-to: lead time + one monthly cycle)
    Available = on hand - reserved + open incoming purchase/production qty
    Order  = max(Target - Available, MOQ)   only if Available < ROP

Note on Target: the proposal wrote Target = D_next + SS. With an imported part
whose lead time is 30 to 40 days, d x L is already about one month of demand,
so D_next + SS can fall below ROP and the order would be negative. Target is
therefore the ROP plus one planning cycle of demand (periodic review, R = 30d).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from aerobike.config import DAYS_PER_MONTH, SERVICE_LEVEL_Z

OK = "OK"
WARNING = "Warning"
CRITICAL = "Critical"


@dataclass(frozen=True)
class ItemParams:
    code: str
    monthly_demand: float   # D_next for this item (units / month)
    d: float                # daily demand
    sigma_d: float          # std dev of daily demand
    lead_days: float        # L
    sigma_lead: float       # sigma_LT
    safety_stock: float
    rop: float
    target: float


@dataclass(frozen=True)
class NetResult:
    code: str
    on_hand: float
    reserved: float
    incoming: float
    available: float
    rop: float
    target: float
    order_qty: float
    severity: str           # OK / Warning / Critical


def safety_stock(d: float, sigma_d: float, lead_days: float, sigma_lead: float,
                 z: float = SERVICE_LEVEL_Z) -> float:
    """Safety stock covering demand and lead-time variability."""
    if min(d, sigma_d, lead_days, sigma_lead) < 0:
        raise ValueError("demand, lead time and their deviations must be >= 0")
    return z * math.sqrt(lead_days * sigma_d ** 2 + d ** 2 * sigma_lead ** 2)


def item_params(code: str, monthly_demand: float, monthly_sigma: float,
                lead_days: float, sigma_lead: float,
                z: float = SERVICE_LEVEL_Z) -> ItemParams:
    """Build SS / ROP / Target for one item from monthly forecast figures.

    Daily sigma assumes independent days: sigma_month / sqrt(30).
    """
    if monthly_demand < 0 or monthly_sigma < 0:
        raise ValueError("monthly demand and sigma must be >= 0")
    d = monthly_demand / DAYS_PER_MONTH
    sigma_d = monthly_sigma / math.sqrt(DAYS_PER_MONTH)
    ss = safety_stock(d, sigma_d, lead_days, sigma_lead, z)
    rop = d * lead_days + ss
    return ItemParams(
        code=code, monthly_demand=monthly_demand, d=d, sigma_d=sigma_d,
        lead_days=lead_days, sigma_lead=sigma_lead,
        safety_stock=round(ss, 2), rop=round(rop, 2),
        target=round(rop + monthly_demand, 2),
    )


def classify(available: float, d: float, lead_days: float, rop: float) -> str:
    """Critical: cannot even cover lead-time demand. Warning: below ROP only."""
    if available >= rop:
        return OK
    if available < d * lead_days:
        return CRITICAL
    return WARNING


def net_requirement(params: ItemParams, on_hand: float, reserved: float,
                    incoming: float, min_qty: float = 1.0) -> NetResult:
    """Net one item against its ROP and return the order quantity (0 = no order)."""
    if on_hand < 0 or reserved < 0 or incoming < 0:
        raise ValueError("stock quantities must be >= 0")
    available = on_hand - reserved + incoming
    severity = classify(available, params.d, params.lead_days, params.rop)
    order_qty = 0.0
    if severity != OK:
        order_qty = float(max(math.ceil(params.target - available), math.ceil(min_qty)))
    return NetResult(
        code=params.code, on_hand=on_hand, reserved=reserved, incoming=incoming,
        available=available, rop=params.rop, target=params.target,
        order_qty=order_qty, severity=severity,
    )
