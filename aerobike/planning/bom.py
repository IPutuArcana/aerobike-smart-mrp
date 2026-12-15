"""Multi-level bill of materials: traversal and demand explosion.

Demand is pushed down level by level: each child needs parent demand x BOM qty.
Variance is propagated the same way (independent parents):
    var(child) = sum( qty^2 x var(parent) )
A cycle in the BOM is a master-data defect and stops the run.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable, Protocol


class BomEdge(Protocol):
    parent: str
    child: str
    qty: float


class BomCycleError(ValueError):
    """Raised when the BOM refers back to one of its own ancestors."""


def children_map(lines: Iterable[BomEdge]) -> dict[str, list[tuple[str, float]]]:
    tree: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for line in lines:
        if line.qty <= 0:
            raise ValueError(f"BOM qty must be > 0 ({line.parent} -> {line.child})")
        tree[line.parent].append((line.child, float(line.qty)))
    return dict(tree)


def low_level_codes(lines: Iterable[BomEdge]) -> dict[str, int]:
    """Deepest level at which each item appears (0 = top). Detects cycles."""
    tree = children_map(lines)
    level: dict[str, int] = {}

    def visit(code: str, depth: int, path: tuple[str, ...]) -> None:
        if code in path:
            raise BomCycleError(" -> ".join(path + (code,)))
        level[code] = max(level.get(code, 0), depth)
        for child, _ in tree.get(code, []):
            visit(child, depth + 1, path + (code,))

    all_children = {c for kids in tree.values() for c, _ in kids}
    for root in [p for p in tree if p not in all_children]:
        visit(root, 0, ())
    if tree and not level:
        raise BomCycleError("BOM has no root item")
    return level


def explode(top_demand: dict[str, float], top_sigma: dict[str, float],
            lines: Iterable[BomEdge]) -> dict[str, tuple[float, float]]:
    """Return {item: (monthly demand, monthly sigma)} for every level."""
    lines = list(lines)
    tree = children_map(lines)
    order = sorted(low_level_codes(lines).items(), key=lambda kv: kv[1])
    demand: dict[str, float] = defaultdict(float)
    variance: dict[str, float] = defaultdict(float)
    for code, qty in top_demand.items():
        demand[code] += qty
        variance[code] += top_sigma.get(code, 0.0) ** 2
    for code, _ in order:                       # parents before children
        for child, qty in tree.get(code, []):
            demand[child] += demand[code] * qty
            variance[child] += (qty ** 2) * variance[code]
    return {code: (demand[code], math.sqrt(variance[code])) for code in demand}


def components_of(code: str, lines: Iterable[BomEdge]) -> list[tuple[str, float]]:
    """Direct children of one item (used by the agent's get_bom tool)."""
    return children_map(lines).get(code, [])
