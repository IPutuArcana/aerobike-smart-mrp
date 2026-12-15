"""Step 1, Ingest: read one consistent ERP snapshot from Odoo through the gateway.

Every value keeps the Odoo record ids it came from, so later steps can record
lineage (Week 13: a recommendation must link back to its source records).
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from aerobike.catalog import BUY, MAKE
from aerobike.governance.store import utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway

FMT = "%Y-%m-%d %H:%M:%S"
LEAD_WINDOW_MONTHS = 12      # lead-time stats use the last 12 months of receipts
MAKE_LEAD_SD_DAYS = 1.0      # assumed variation of in-house production lead time


@dataclass(frozen=True)
class BomRow:
    parent: str
    child: str
    qty: float


@dataclass(frozen=True)
class LeadSample:
    po_id: int
    move_id: int
    approved: str
    received: str
    days: float


@dataclass(frozen=True)
class OpenIncoming:
    po_id: int
    line_id: int
    qty_open: float
    date_planned: str


@dataclass(frozen=True)
class ItemMaster:
    id: int
    code: str
    name: str
    kind: str
    cost: float
    produce_delay: float = 0.0
    supplier_id: int | None = None
    supplier_delay: float = 0.0
    min_qty: float = 1.0
    price: float = 0.0


@dataclass(frozen=True)
class Snapshot:
    as_of: datetime
    snapshot_at: str
    items: dict[str, ItemMaster]
    bom: tuple[BomRow, ...]
    demand: dict[str, list[tuple[date, float]]]
    depletion: dict[str, dict[date, float]]
    demand_sources: dict[str, list[int]]
    lead_samples: dict[str, list[LeadSample]]
    stock: dict[str, tuple[float, float]]
    incoming: dict[str, list[OpenIncoming]]
    orderpoints: dict[str, dict]
    issues: list[str] = field(default_factory=list)


def parse(ts: str) -> datetime:
    return datetime.strptime(ts[:19], FMT)


def month_start(ts: str) -> date:
    d = parse(ts)
    return date(d.year, d.month, 1)


def read_items(gw: OdooGateway) -> tuple[dict[str, ItemMaster], tuple[BomRow, ...]]:
    prods = gw.search_read("product.product", [["active", "=", True]],
                           ["default_code", "name", "product_tmpl_id", "standard_price"])
    by_id = {p["id"]: p for p in prods if p.get("default_code")}
    tmpl_to_code = {m2o_id(p["product_tmpl_id"]): p["default_code"] for p in by_id.values()}
    boms = gw.search_read("mrp.bom", [], ["product_tmpl_id", "produce_delay"])
    bom_parent = {b["id"]: tmpl_to_code.get(m2o_id(b["product_tmpl_id"])) for b in boms}
    produce_delay = {bom_parent[b["id"]]: float(b.get("produce_delay") or 0) for b in boms}
    lines = gw.search_read("mrp.bom.line", [], ["bom_id", "product_id", "product_qty"])
    bom = tuple(BomRow(bom_parent[m2o_id(l["bom_id"])], by_id[m2o_id(l["product_id"])]["default_code"],
                       float(l["product_qty"]))
                for l in lines if bom_parent.get(m2o_id(l["bom_id"])) and m2o_id(l["product_id"]) in by_id)
    sellers = gw.search_read("product.supplierinfo", [],
                             ["partner_id", "product_tmpl_id", "delay", "min_qty", "price"])
    seller_by_code = {tmpl_to_code.get(m2o_id(s["product_tmpl_id"])): s for s in sellers}
    makes = {b.parent for b in bom}
    items = {}
    for p in by_id.values():
        code = p["default_code"]
        s = seller_by_code.get(code) or {}
        items[code] = ItemMaster(
            id=p["id"], code=code, name=p["name"], kind=MAKE if code in makes else BUY,
            cost=float(p.get("standard_price") or 0), produce_delay=produce_delay.get(code, 0.0),
            supplier_id=m2o_id(s.get("partner_id")), supplier_delay=float(s.get("delay") or 0),
            min_qty=float(s.get("min_qty") or 1), price=float(s.get("price") or 0))
    return items, bom


def read_demand(gw: OdooGateway, items: dict[str, ItemMaster], as_of: datetime):
    code_of = {i.id: c for c, i in items.items()}
    orders = gw.search_read("sale.order", [["state", "in", ["sale", "done"]]], ["date_order"])
    order_month = {o["id"]: month_start(o["date_order"]) for o in orders}
    lines = gw.search_read("sale.order.line", [["order_id", "in", list(order_month)]],
                           ["order_id", "product_id", "product_uom_qty"])
    cutoff = date(as_of.year, as_of.month, 1)          # current month is incomplete
    totals: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    sources: dict[str, list[int]] = defaultdict(list)
    for l in lines:
        code, month = code_of.get(m2o_id(l["product_id"])), order_month[m2o_id(l["order_id"])]
        if code and month < cutoff:
            totals[code][month] += float(l["product_uom_qty"])
            sources[code].append(l["id"])
    series = {}
    for code, by_month in totals.items():
        first, out, m = min(by_month), [], min(by_month)
        while m < cutoff:                                # fill gaps with explicit zeros
            out.append((m, by_month.get(m, 0.0)))
            m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        series[code] = out
    moves = gw.search_read("stock.move", [["state", "=", "done"], ["location_dest_usage", "=", "customer"]],
                           ["product_id", "quantity", "date"])
    depletion: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    for mv in moves:
        code = code_of.get(m2o_id(mv["product_id"]))
        if code:
            depletion[code][month_start(mv["date"])] += float(mv["quantity"])
    return series, {c: dict(v) for c, v in depletion.items()}, dict(sources)


def read_purchasing(gw: OdooGateway, items: dict[str, ItemMaster]):
    code_of = {i.id: c for c, i in items.items()}
    pos = {p["id"]: p for p in gw.search_read("purchase.order", [["state", "in", ["purchase", "done"]]],
                                              ["date_approve", "state"])}
    lines = gw.search_read("purchase.order.line", [["order_id", "in", list(pos)]],
                           ["order_id", "product_id", "product_qty", "date_planned"])
    receipts = gw.search_read("stock.move", [["state", "=", "done"], ["location_usage", "=", "supplier"]],
                              ["purchase_line_id", "quantity", "date"])
    received_by_line: dict[int, list[dict]] = defaultdict(list)
    for mv in receipts:
        if m2o_id(mv.get("purchase_line_id")):
            received_by_line[m2o_id(mv["purchase_line_id"])].append(mv)
    samples: dict[str, list[LeadSample]] = defaultdict(list)
    incoming: dict[str, list[OpenIncoming]] = defaultdict(list)
    for l in lines:
        code, po = code_of.get(m2o_id(l["product_id"])), pos[m2o_id(l["order_id"])]
        if not code:
            continue
        got = received_by_line.get(l["id"], [])
        for mv in got:
            days = (parse(mv["date"]) - parse(po["date_approve"])).total_seconds() / 86400
            samples[code].append(LeadSample(po["id"], mv["id"], po["date_approve"], mv["date"], round(days, 2)))
        open_qty = float(l["product_qty"]) - sum(float(mv["quantity"]) for mv in got)
        if open_qty > 0:
            incoming[code].append(OpenIncoming(po["id"], l["id"], open_qty, l["date_planned"]))
    return dict(samples), dict(incoming)


def read_stock(gw: OdooGateway, items: dict[str, ItemMaster]):
    code_of = {i.id: c for c, i in items.items()}
    wh = gw.search_read("stock.warehouse", [], ["lot_stock_id"], limit=1)
    loc = m2o_id(wh[0]["lot_stock_id"]) if wh else None
    quants = gw.search_read("stock.quant", [["location_id", "=", loc]],
                            ["product_id", "quantity", "reserved_quantity"])
    stock: dict[str, tuple[float, float]] = {}
    for q in quants:
        code = code_of.get(m2o_id(q["product_id"]))
        if code:
            on, res = stock.get(code, (0.0, 0.0))
            stock[code] = (on + float(q["quantity"]), res + float(q["reserved_quantity"] or 0))
    ops = gw.search_read("stock.warehouse.orderpoint", [],
                         ["product_id", "product_min_qty", "product_max_qty"])
    orderpoints = {code_of[m2o_id(o["product_id"])]: o for o in ops if m2o_id(o["product_id"]) in code_of}
    return stock, orderpoints


def take_snapshot(gw: OdooGateway, as_of: datetime) -> Snapshot:
    items, bom = read_items(gw)
    demand, depletion, sources = read_demand(gw, items, as_of)
    samples, incoming = read_purchasing(gw, items)
    stock, orderpoints = read_stock(gw, items)
    return Snapshot(as_of=as_of, snapshot_at=utc_now(), items=items, bom=bom, demand=demand,
                    depletion=depletion, demand_sources=sources, lead_samples=samples,
                    stock=stock, incoming=incoming, orderpoints=orderpoints)


def lead_time_stats(item: ItemMaster, samples: list[LeadSample], as_of: datetime) -> tuple[float, float, list[int]]:
    """(mean days, sd days, source PO ids). Negative samples are rejected as invalid."""
    if item.kind == MAKE:
        return item.produce_delay, MAKE_LEAD_SD_DAYS, []
    valid = [s for s in samples if s.days >= 0
             and (as_of - parse(s.received)).days <= LEAD_WINDOW_MONTHS * 31]
    if len(valid) < 2:                          # not enough evidence: fall back to supplier delay
        return item.supplier_delay, item.supplier_delay * 0.25, [s.po_id for s in valid]
    days = [s.days for s in valid]
    return round(statistics.mean(days), 2), round(statistics.stdev(days), 2), [s.po_id for s in valid]
