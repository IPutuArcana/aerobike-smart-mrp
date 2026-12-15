"""Data quality gate run before every planning cycle (Week 13, six dimensions).

blocking     : the whole run stops (status BLOCKED), nothing is written to Odoo
item_blocks  : that item is not planned; an exception case asks for verification
warnings     : reported and logged, planning continues

Rule: unknown is never treated as zero. A product with no stock record is not
"0 in stock", it is "stock unknown" and goes to NEEDS_VERIFICATION (Week 12).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from aerobike.catalog import BUY
from aerobike.config import STALE_DATA_HOURS
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.bom import BomCycleError, low_level_codes
from aerobike.planning.ingest import Snapshot

RECONCILE_TOLERANCE = 0.02


class StaleDataError(RuntimeError):
    """The data is older than the freshness limit for a consequential action."""


@dataclass
class QualityReport:
    blocking: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    item_blocks: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.blocking

    def as_dict(self) -> dict:
        return {"blocking": self.blocking, "warnings": self.warnings,
                "item_blocks": self.item_blocks}


def check_snapshot(snap: Snapshot, gw: OdooGateway | None = None) -> QualityReport:
    rep = QualityReport()
    _uniqueness(rep, gw)
    _referential(rep, snap)
    _completeness(rep, snap)
    _validity(rep, snap)
    _consistency(rep, snap)
    _timeliness(rep, snap)
    return rep


def _uniqueness(rep: QualityReport, gw: OdooGateway | None) -> None:
    if gw is None:
        return
    codes = [p["default_code"] for p in gw.search_read("product.product", [["active", "=", True]],
                                                       ["default_code"]) if p.get("default_code")]
    for code, n in Counter(codes).items():
        if n > 1:
            rep.blocking.append(f"Uniqueness: product code {code} is used by {n} products")


def _referential(rep: QualityReport, snap: Snapshot) -> None:
    try:
        low_level_codes(snap.bom)
    except BomCycleError as exc:
        rep.blocking.append(f"Referential: BOM cycle {exc}")
    except ValueError as exc:
        rep.blocking.append(f"Validity: {exc}")
    for row in snap.bom:
        for code in (row.parent, row.child):
            if code not in snap.items:
                rep.blocking.append(f"Referential: BOM uses unknown product {code}")


def _completeness(rep: QualityReport, snap: Snapshot) -> None:
    parents = {r.parent for r in snap.bom}
    tops = parents - {r.child for r in snap.bom}
    for code in sorted(tops):
        if code not in snap.demand:
            rep.blocking.append(f"Completeness: no sales history for finished good {code}")
    for code, item in sorted(snap.items.items()):
        if item.kind == BUY and not item.supplier_id:
            rep.item_blocks[code] = "no approved supplier (product.supplierinfo missing)"
        elif code not in snap.stock:
            rep.item_blocks[code] = "no stock record: stock is unknown, not zero"


def _validity(rep: QualityReport, snap: Snapshot) -> None:
    for code, (on_hand, reserved) in snap.stock.items():
        if on_hand < 0 or reserved < 0:
            rep.item_blocks[code] = f"negative stock on_hand={on_hand} reserved={reserved}"
        elif reserved > on_hand:
            rep.warnings.append(f"Validity: {code} reserved {reserved} exceeds on hand {on_hand}")
    for code, samples in snap.lead_samples.items():
        bad = [s for s in samples if s.days < 0]
        if bad:
            rep.warnings.append(f"Validity: {code} has {len(bad)} receipt(s) dated before PO "
                                f"approval (PO {bad[0].po_id}); rejected from lead-time stats")


def _consistency(rep: QualityReport, snap: Snapshot) -> None:
    """Reconcile sales lines against stock depletion; report, never overwrite."""
    for code, series in snap.demand.items():
        moves = snap.depletion.get(code)
        if not moves:
            rep.warnings.append(f"Consistency: {code} has no depletion moves to reconcile")
            continue
        for month, qty in series:
            moved = moves.get(month, 0.0)
            if qty and abs(moved - qty) / qty > RECONCILE_TOLERANCE:
                rep.warnings.append(f"Consistency: {code} {month:%Y-%m} sales {qty:g} "
                                    f"vs depletion {moved:g}")


def _timeliness(rep: QualityReport, snap: Snapshot) -> None:
    last_needed = date(snap.as_of.year, snap.as_of.month, 1)
    for code, series in snap.demand.items():
        if series and (last_needed.year * 12 + last_needed.month) - \
                (series[-1][0].year * 12 + series[-1][0].month) > 1:
            rep.blocking.append(f"Timeliness: {code} sales history ends {series[-1][0]:%Y-%m}")


def assert_fresh(snapshot_at: str, now: datetime | None = None,
                 max_hours: float = STALE_DATA_HOURS) -> None:
    """Refuse to act on data older than the freshness limit (Week 13 slide 27)."""
    taken = datetime.strptime(snapshot_at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    age_h = (now - taken).total_seconds() / 3600
    if age_h > max_hours:
        raise StaleDataError(f"data is {age_h:.1f} h old; limit is {max_hours} h, re-read Odoo")
