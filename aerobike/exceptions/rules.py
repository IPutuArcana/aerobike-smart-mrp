"""Supply shortage rule (Week 10, Brandon's Q1).

    Available = on hand - reserved + incoming that arrives inside the window
    Required  = d x L_new + SS
    Exception when Available < Required; shortage = Required - Available
    Critical  when Available < d x L_new (cannot cover lead-time demand at all)

Worked example from the Week 10 checklist (d = 20/day, SS = 100):
    before: L = 30, PO-0042 300 units on day 20  -> 800 >= 700, no exception
    after : L = 40, PO-0042 moved to day 45      -> 500 <  900, shortage 400
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

from aerobike.planning.inventory import CRITICAL, OK, WARNING


@dataclass(frozen=True)
class ShortageCheck:
    available: float
    required: float
    shortage: float
    severity: str                  # OK / Warning / Critical
    counted_incoming: float
    excluded_incoming: float


def check_supply_shortage(on_hand: float, reserved: float,
                          incoming: Iterable[tuple[float, datetime]], as_of: datetime,
                          d: float, lead_days: float, safety_stock: float) -> ShortageCheck:
    if min(on_hand, reserved, d, lead_days, safety_stock) < 0:
        raise ValueError("inputs must be >= 0")
    window_end = as_of + timedelta(days=lead_days)
    counted = excluded = 0.0
    for qty, arrival in incoming:
        if arrival <= window_end:
            counted += qty
        else:
            excluded += qty
    available = on_hand - reserved + counted
    required = d * lead_days + safety_stock
    if available >= required:
        severity = OK
    elif available < d * lead_days:
        severity = CRITICAL
    else:
        severity = WARNING
    return ShortageCheck(available=round(available, 2), required=round(required, 2),
                         shortage=round(max(0.0, required - available), 2), severity=severity,
                         counted_incoming=counted, excluded_incoming=excluded)
