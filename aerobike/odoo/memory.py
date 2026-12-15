"""In-memory stand-in for the Odoo 17 external API.

It answers the same execute(model, method, ...) calls as JsonRpcOdoo, with Odoo
model and field names, so the planning code runs unchanged when Docker/Odoo is
not available (unit tests, offline demo). It is a simulation: it does not run
Odoo business logic such as reservations or procurement rules.
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Callable

from aerobike.odoo.client import OdooError

MANY2ONE: dict[str, dict[str, str]] = {
    "product.product": {"product_tmpl_id": "product.template"},
    "product.supplierinfo": {"partner_id": "res.partner", "product_tmpl_id": "product.template"},
    "mrp.bom": {"product_tmpl_id": "product.template", "product_id": "product.product"},
    "mrp.bom.line": {"bom_id": "mrp.bom", "product_id": "product.product"},
    "stock.quant": {"product_id": "product.product", "location_id": "stock.location"},
    "stock.move": {"product_id": "product.product", "location_id": "stock.location",
                   "location_dest_id": "stock.location",
                   "purchase_line_id": "purchase.order.line"},
    "sale.order": {"partner_id": "res.partner"},
    "sale.order.line": {"order_id": "sale.order", "product_id": "product.product"},
    "purchase.order": {"partner_id": "res.partner"},
    "purchase.order.line": {"order_id": "purchase.order", "product_id": "product.product"},
    "stock.warehouse.orderpoint": {"product_id": "product.product",
                                   "location_id": "stock.location",
                                   "warehouse_id": "stock.warehouse"},
    "mrp.production": {"product_id": "product.product", "bom_id": "mrp.bom"},
    "stock.location": {}, "stock.warehouse": {"lot_stock_id": "stock.location"},
    "res.partner": {}, "product.template": {},
    "account.move": {"partner_id": "res.partner"},
    "account.move.line": {"move_id": "account.move", "product_id": "product.product",
                          "purchase_line_id": "purchase.order.line"},
}
ONE2MANY: dict[tuple[str, str], tuple[str, str]] = {
    ("purchase.order", "order_line"): ("purchase.order.line", "order_id"),
    ("sale.order", "order_line"): ("sale.order.line", "order_id"),
    ("mrp.bom", "bom_line_ids"): ("mrp.bom.line", "bom_id"),
    ("account.move", "invoice_line_ids"): ("account.move.line", "move_id"),
}
DEFAULTS: dict[str, dict[str, Any]] = {
    "purchase.order": {"state": "draft"},
    "sale.order": {"state": "draft"},
    "mrp.production": {"state": "draft"},
    "account.move": {"state": "draft"},
    "stock.quant": {"reserved_quantity": 0.0},
    "purchase.order.line": {"qty_received": 0.0},
    "product.product": {"active": True},
    "stock.warehouse.orderpoint": {"trigger": "manual"},
}
_OPS: dict[str, Callable[[Any, Any], bool]] = {
    "=": lambda a, b: a == b, "!=": lambda a, b: a != b,
    "<": lambda a, b: a is not None and a < b, "<=": lambda a, b: a is not None and a <= b,
    ">": lambda a, b: a is not None and a > b, ">=": lambda a, b: a is not None and a >= b,
    "in": lambda a, b: a in b, "not in": lambda a, b: a not in b,
    "ilike": lambda a, b: str(b).lower() in str(a or "").lower(),
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class InMemoryOdoo:
    def __init__(self, clock: Callable[[], str] = _now) -> None:
        self.tables: dict[str, dict[int, dict[str, Any]]] = {m: {} for m in MANY2ONE}
        self._next_id = 1
        self.clock = clock
        self.calls: list[tuple[str, str]] = []

    # ---- public API, same shape as JsonRpcOdoo.execute ----
    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        if model not in self.tables:
            raise OdooError(f"Object {model} doesn't exist")
        self.calls.append((model, method))
        handler = getattr(self, f"_m_{method}", None)
        if handler is None:
            raise OdooError(f"Method {method} not available in memory backend")
        return handler(model, *args, **kwargs)

    # ---- methods ----
    def _m_create(self, model: str, vals: dict[str, Any], **_: Any) -> int:
        if not isinstance(vals, dict):
            raise OdooError("create expects one dict of values")
        rec_id = self._next_id
        self._next_id += 1
        row = {"id": rec_id, **DEFAULTS.get(model, {})}
        children = []
        for key, value in vals.items():
            if (model, key) in ONE2MANY:
                children.append((key, value))
            else:
                row[key] = value
        row["create_date"] = row["write_date"] = self.clock()
        self.tables[model][rec_id] = row
        for key, commands in children:
            child_model, inverse = ONE2MANY[(model, key)]
            for cmd in commands:
                if cmd[0] != 0:
                    raise OdooError("only (0, 0, vals) commands are supported")
                self._m_create(child_model, {**cmd[2], inverse: rec_id})
        return rec_id

    def _m_write(self, model: str, ids: list[int], vals: dict[str, Any], **_: Any) -> bool:
        for rec_id in ids:
            if rec_id not in self.tables[model]:
                raise OdooError(f"Record {model}({rec_id}) does not exist")
            self.tables[model][rec_id].update(vals)
            self.tables[model][rec_id]["write_date"] = self.clock()
        return True

    def _m_unlink(self, model: str, ids: list[int], **_: Any) -> bool:
        for rec_id in ids:
            self.tables[model].pop(rec_id, None)
        return True

    def _m_search(self, model: str, domain: list | None = None, limit: int | None = None,
                  order: str | None = None, **_: Any) -> list[int]:
        rows = [r for r in self.tables[model].values() if self._match(r, domain or [])]
        if order:
            for part in reversed(order.split(",")):
                name, *direction = part.strip().split()
                rows.sort(key=lambda r: (r.get(name) is None, r.get(name)),
                          reverse=bool(direction and direction[0].lower() == "desc"))
        ids = [r["id"] for r in rows]
        return ids[:limit] if limit else ids

    def _m_search_count(self, model: str, domain: list | None = None, **_: Any) -> int:
        return len(self._m_search(model, domain))

    def _m_read(self, model: str, ids: list[int], fields: list[str] | None = None,
                **_: Any) -> list[dict[str, Any]]:
        return [self._present(model, self.tables[model][i], fields)
                for i in ids if i in self.tables[model]]

    def _m_search_read(self, model: str, domain: list | None = None,
                       fields: list[str] | None = None, limit: int | None = None,
                       order: str | None = None, **_: Any) -> list[dict[str, Any]]:
        return self._m_read(model, self._m_search(model, domain, limit, order), fields)

    # ---- helpers ----
    def _match(self, row: dict[str, Any], domain: list) -> bool:
        for term in domain:
            if isinstance(term, str):
                raise OdooError("only implicit AND domains are supported in memory backend")
            field, op, value = term
            if op not in _OPS:
                raise OdooError(f"operator {op} not supported")
            if not _OPS[op](row.get(field), value):
                return False
        return True

    def _display(self, model: str, rec_id: int | None) -> Any:
        if not rec_id or rec_id not in self.tables.get(model, {}):
            return False
        rec = self.tables[model][rec_id]
        code = rec.get("default_code")
        name = rec.get("name", f"{model},{rec_id}")
        return [rec_id, f"[{code}] {name}" if code else name]

    def _present(self, model: str, row: dict[str, Any], fields: list[str] | None) -> dict[str, Any]:
        out = {"id": row["id"]}
        for key in fields or [k for k in row if k != "id"]:
            value = row.get(key, False)
            comodel = MANY2ONE.get(model, {}).get(key)
            out[key] = self._display(comodel, value) if comodel else copy.deepcopy(value)
        return out
