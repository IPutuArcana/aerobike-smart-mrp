"""Write the synthetic Aerobike dataset into Odoo (or the in-memory stand-in).

This is an administrator setup step, so it uses the raw client and not the
planning gateway. History is loaded the way it would look after it happened:
  * sale orders are created in draft, then set to 'sale' (no new deliveries are
    launched), and each line gets a done outgoing stock.move (stock depletion)
  * purchase orders are created in draft, then set to 'purchase' with their
    approval date; each received one gets a done incoming stock.move linked by
    purchase_line_id (actual receipt date = lead-time evidence)
  * opening stock is applied as an inventory adjustment on stock.quant
  * reordering rules start with last year's static min/max, trigger = manual,
    so Odoo's own scheduler does not create orders behind the planner's back
Seeding refuses to run twice (business key default_code must stay unique).
"""

from __future__ import annotations

import logging
from typing import Any

from aerobike.catalog import BOM, MAKE, PRODUCTS, SUPPLIERS  # noqa: F401
from aerobike.data.generator import PRODUCE_DELAY_DAYS, Dataset
from aerobike.odoo import m2o_id
from aerobike.odoo.client import OdooError, OdooLike
from aerobike.odoo.memory import InMemoryOdoo

log = logging.getLogger(__name__)


class AlreadySeeded(RuntimeError):
    pass


class Loader:
    def __init__(self, odoo: OdooLike) -> None:
        self.odoo = odoo
        self.memory = isinstance(odoo, InMemoryOdoo)
        self.product_ids: dict[str, int] = {}
        self.tmpl_ids: dict[str, int] = {}
        self.uom_ids: dict[str, int] = {}
        self.partner_ids: dict[str, int] = {}
        self.moves_ok = True

    def x(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        return self.odoo.execute(model, method, *args, **kwargs)

    # ---- master data ----
    def locations(self) -> None:
        if self.memory:
            stock = self.x("stock.location", "create", {"name": "WH/Stock", "usage": "internal"})
            self.wh = self.x("stock.warehouse", "create", {"name": "Aerobike Taichung",
                                                           "code": "WH", "lot_stock_id": stock})
            self.stock_loc = stock
            self.cust_loc = self.x("stock.location", "create", {"name": "Partners/Customers",
                                                                "usage": "customer"})
            self.supp_loc = self.x("stock.location", "create", {"name": "Partners/Vendors",
                                                                "usage": "supplier"})
            return
        wh = self.x("stock.warehouse", "search_read", [], fields=["lot_stock_id"], limit=1)[0]
        self.wh, self.stock_loc = wh["id"], m2o_id(wh["lot_stock_id"])
        self.cust_loc = self.x("stock.location", "search", [["usage", "=", "customer"]], limit=1)[0]
        self.supp_loc = self.x("stock.location", "search", [["usage", "=", "supplier"]], limit=1)[0]

    def partners(self, customers: set[str]) -> None:
        for sup in SUPPLIERS:
            self.partner_ids[sup.name] = self.x("res.partner", "create", {
                "name": sup.name, "supplier_rank": 1, "is_company": True})
        for name in sorted(customers):
            self.partner_ids[name] = self.x("res.partner", "create", {
                "name": name, "customer_rank": 1, "is_company": True})

    def products(self) -> None:
        for p in PRODUCTS:
            vals: dict[str, Any] = {"name": p.name, "default_code": p.code,
                                    "standard_price": p.cost, "list_price": p.sale_price,
                                    "sale_ok": p.sale_price > 0, "purchase_ok": p.kind != MAKE}
            if self.memory:
                vals["product_tmpl_id"] = self.x("product.template", "create", {"name": p.name})
            else:
                vals["detailed_type"] = "product"
            pid = self.x("product.product", "create", vals)
            row = self.x("product.product", "read", [pid], fields=["product_tmpl_id", "uom_id"])[0]
            self.product_ids[p.code] = pid
            self.tmpl_ids[p.code] = m2o_id(row["product_tmpl_id"])
            self.uom_ids[p.code] = m2o_id(row.get("uom_id"))
            if p.supplier:
                self.x("product.supplierinfo", "create", {
                    "partner_id": self.partner_ids[p.supplier],
                    "product_tmpl_id": self.tmpl_ids[p.code],
                    "delay": next(s.lead_mean_days for s in SUPPLIERS if s.name == p.supplier),
                    "min_qty": p.min_qty, "price": p.cost})

    def boms(self) -> None:
        for parent in sorted({line.parent for line in BOM}):
            self.x("mrp.bom", "create", {
                "product_tmpl_id": self.tmpl_ids[parent], "product_qty": 1, "type": "normal",
                "produce_delay": int(PRODUCE_DELAY_DAYS[parent]),
                "bom_line_ids": [(0, 0, {"product_id": self.product_ids[l.child],
                                         "product_qty": l.qty}) for l in BOM if l.parent == parent]})

    # ---- history ----
    def move(self, code: str, qty: float, src: int, dst: int, when: str,
             extra: dict[str, Any] | None = None) -> None:
        if not self.moves_ok:
            return
        vals = {"name": f"HIST {code}", "product_id": self.product_ids[code],
                "product_uom_qty": qty, "quantity": qty, "location_id": src,
                "location_dest_id": dst, "state": "done", "date": when, **(extra or {})}
        if self.memory:
            vals["location_dest_usage"] = "customer" if dst == self.cust_loc else "internal"
            vals["location_usage"] = "supplier" if src == self.supp_loc else "internal"
        elif self.uom_ids.get(code):
            vals["product_uom"] = self.uom_ids[code]
        try:
            self.x("stock.move", "create", vals)
        except OdooError as exc:
            self.moves_ok = False
            log.warning("stock.move history not loaded (%s); demand falls back to sale lines", exc)

    def sales(self, data: Dataset) -> None:
        for row in data.sales:
            so = self.x("sale.order", "create", {
                "partner_id": self.partner_ids[row["customer"]], "date_order": row["date"],
                "order_line": [(0, 0, {"product_id": self.product_ids[row["code"]],
                                       "product_uom_qty": row["qty"]})]})
            self.x("sale.order", "write", [so], {"state": "sale", "date_order": row["date"]})
            self.move(row["code"], row["qty"], self.stock_loc, self.cust_loc, row["date"])

    def purchases(self, data: Dataset) -> None:
        for row in data.purchases:
            po = self.x("purchase.order", "create", {
                "partner_id": self.partner_ids[row["supplier"]], "origin": "HISTORY",
                "date_order": row["approved"],
                "order_line": [(0, 0, {"product_id": self.product_ids[row["code"]],
                                       "product_qty": row["qty"], "price_unit": row["price"],
                                       "date_planned": row["planned"]})]})
            self.x("purchase.order", "write", [po], {"state": "purchase",
                                                     "date_approve": row["approved"]})
            if row["received"]:
                line = self.x("purchase.order.line", "search", [["order_id", "=", po]])[0]
                self.move(row["code"], row["qty"], self.supp_loc, self.stock_loc,
                          row["received"], {"purchase_line_id": line})

    def stock(self, data: Dataset) -> None:
        for code, (on_hand, reserved) in data.stock.items():
            pid = self.product_ids[code]
            if self.memory:
                self.x("stock.quant", "create", {"product_id": pid, "location_id": self.stock_loc,
                                                 "quantity": on_hand, "reserved_quantity": reserved})
                continue
            qid = self.x("stock.quant", "create", {"product_id": pid, "location_id": self.stock_loc,
                                                   "inventory_quantity": on_hand},
                         context={"inventory_mode": True})
            self.x("stock.quant", "action_apply_inventory", [qid])
        for code, (mn, mx) in data.orderpoints.items():
            self.x("stock.warehouse.orderpoint", "create", {
                "product_id": self.product_ids[code], "location_id": self.stock_loc,
                "warehouse_id": self.wh, "product_min_qty": mn, "product_max_qty": mx,
                "trigger": "manual"})


def load(odoo: OdooLike, data: Dataset) -> dict[str, int]:
    """Load everything; returns product ids by code."""
    if odoo.execute("product.product", "search_count", [["default_code", "=", "AB-CITY"]]):
        raise AlreadySeeded("Aerobike data already exists in this database; not loading twice")
    loader = Loader(odoo)
    loader.locations()
    loader.partners({row["customer"] for row in data.sales})
    loader.products()
    loader.boms()
    loader.sales(data)
    loader.purchases(data)
    loader.stock(data)
    log.info("seeded %d sale lines, %d purchase orders", len(data.sales), len(data.purchases))
    return loader.product_ids
