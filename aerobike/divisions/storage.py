"""Warehouse storage limit for lithium cells (fire-code room capacity).

cap_target      planning never asks for more stock than the room may hold:
                Target = min(Target, limit), but never below the ROP
storage_notice  after Procurement creates an emergency RFQ, Warehouse is told
                when the worst-case peak (stock + every open receipt + the new
                order, before any consumption) would exceed the room limit

Kept apart from warehouse.py so planning can use it without importing the
event workflow.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from aerobike.config import STORAGE_LIMITS
from aerobike.exceptions.cases import open_case
from aerobike.governance.store import Store
from aerobike.planning.inventory import ItemParams

ACTOR = "aerobike.bot"


def cap_target(params: ItemParams, limits: dict[str, float] | None = None) -> tuple[ItemParams, float | None]:
    """Return (params with Target capped, the limit applied or None)."""
    limit = (STORAGE_LIMITS if limits is None else limits).get(params.code)
    if limit is None or params.target <= limit:
        return params, None
    return dataclasses.replace(params, target=round(max(limit, params.rop), 2)), limit


def peak_projection(on_hand: float, open_incoming: float, new_qty: float,
                    limit: float) -> dict[str, float]:
    peak = on_hand + open_incoming + new_qty
    return {"on_hand": on_hand, "open_incoming": open_incoming, "new_order": new_qty,
            "peak": peak, "limit": limit, "over_by": max(0.0, peak - limit)}


def storage_notice(store: Store, code: str, supply: dict[str, Any], new_qty: float,
                   parent_case_id: int, limits: dict[str, float] | None = None) -> int | None:
    """Open a STORAGE_LIMIT case for the Warehouse Manager if the peak is too high."""
    limit = (STORAGE_LIMITS if limits is None else limits).get(code)
    if limit is None:
        return None
    proj = peak_projection(supply["on_hand"], sum(q for q, *_ in supply["incoming"]), new_qty, limit)
    if proj["over_by"] <= 0:
        return None
    case_id, _ = open_case(store, f"STORAGE:{code}:CASE-{parent_case_id}", "STORAGE_LIMIT", code,
                           "Warning", "READY_FOR_REVIEW", proj["over_by"],
                           {**proj, "from_case": parent_case_id,
                            "ask": "stagger deliveries or book overflow storage"}, ACTOR)
    return case_id
