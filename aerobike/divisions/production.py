"""Production division: assembly-line capacity and which work orders a shortage hits.

capacity_check  bikes planned for one month against the shared assembly line
parents_of      walks the BOM upwards (LI-CELL-21700 -> BAT-PACK-36V -> both bikes)
affected_work   open work orders (draft or confirmed) for those parents, read from Odoo

Used by: planning/run.py (capacity check every planning run), sales.py (impact of
a large order), exceptions/events.py (a supplier shortage lists the work orders
it puts at risk).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from aerobike.config import ASSEMBLY_CAPACITY_PER_MONTH
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.bom import BomEdge
from aerobike.planning.ingest import read_items

OPEN_MO_STATES = ["draft", "confirmed", "progress"]


@dataclass(frozen=True)
class CapacityCheck:
    load: float          # bikes planned this month
    capacity: float      # bikes the line can build this month
    utilization: float   # load / capacity
    over_by: float       # bikes above capacity (0 if it fits)

    @property
    def over(self) -> bool:
        return self.over_by > 0

    def as_dict(self) -> dict[str, float]:
        return {"load": self.load, "capacity": self.capacity,
                "utilization": self.utilization, "over_by": self.over_by}


def capacity_check(bikes: dict[str, float],
                   capacity: float = ASSEMBLY_CAPACITY_PER_MONTH) -> CapacityCheck:
    if capacity <= 0:
        raise ValueError("capacity must be > 0")
    if any(q < 0 for q in bikes.values()):
        raise ValueError("planned quantities must be >= 0")
    load = round(sum(bikes.values()), 2)
    return CapacityCheck(load=load, capacity=float(capacity),
                         utilization=round(load / capacity, 4),
                         over_by=round(max(0.0, load - capacity), 2))


def finished_goods(bom: Iterable[BomEdge]) -> set[str]:
    """Items that are a parent but never a child: the bikes."""
    rows = list(bom)
    return {r.parent for r in rows} - {r.child for r in rows}


def parents_of(code: str, bom: Iterable[BomEdge]) -> list[str]:
    """Every item above `code` in the BOM, at any level."""
    rows = list(bom)
    found: list[str] = []
    frontier = [code]
    while frontier:
        current = frontier.pop()
        for r in rows:
            if r.child == current and r.parent not in found:
                found.append(r.parent)
                frontier.append(r.parent)
    return sorted(found)


def affected_work(gw: OdooGateway, code: str) -> dict[str, Any]:
    """Parents of a component and the open work orders that need it."""
    items, bom = read_items(gw)
    parents = parents_of(code, bom)
    ids = [items[p].id for p in parents if p in items]
    mos = gw.search_read("mrp.production", [["state", "in", OPEN_MO_STATES],
                                            ["product_id", "in", ids]],
                         ["product_id", "product_qty", "state", "origin"]) if ids else []
    code_of = {i.id: c for c, i in items.items()}
    return {"parents": parents,
            "open_work_orders": [{"id": m["id"], "product": code_of.get(m2o_id(m["product_id"])),
                                  "qty": float(m["product_qty"]), "state": m["state"],
                                  "origin": m.get("origin") or ""} for m in mos]}
