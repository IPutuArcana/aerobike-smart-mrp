"""The only path from planning code and the AI agent into Odoo.

Trust boundary (Week 8, 10, 13): reads are allowed on the planning models; the
only writes are
  * create a DRAFT mrp.production or DRAFT purchase.order tagged with our origin
  * set min/max on stock.warehouse.orderpoint
No confirm, cancel, delete or state change exists here, so neither a bug nor a
prompt-injected model can approve an order. Every write and every blocked
attempt is reported to the audit callback.
"""

from __future__ import annotations

from typing import Any, Callable

from aerobike.config import ORIGIN_PREFIX
from aerobike.odoo.client import OdooLike

READ_METHODS = frozenset({"search_read", "read", "search", "search_count", "fields_get"})
READ_MODELS = frozenset({
    "product.product", "product.template", "product.supplierinfo", "res.partner",
    "mrp.bom", "mrp.bom.line", "mrp.production", "stock.quant", "stock.move",
    "stock.location", "stock.warehouse", "stock.warehouse.orderpoint",
    "sale.order", "sale.order.line", "purchase.order", "purchase.order.line",
    "account.move", "account.move.line",          # Finance: vendor bills, read only
})
DRAFT_CREATE_MODELS = frozenset({"mrp.production", "purchase.order"})
ORDERPOINT_FIELDS = frozenset({"product_min_qty", "product_max_qty"})
ORDERPOINT_CREATE_FIELDS = ORDERPOINT_FIELDS | {"product_id", "location_id", "warehouse_id",
                                                 "trigger", "name"}

AuditFn = Callable[[str, dict[str, Any]], None]


class GuardrailViolation(PermissionError):
    """A call outside the allowlist. The call never reaches Odoo."""


class OdooGateway:
    def __init__(self, odoo: OdooLike, audit: AuditFn | None = None,
                 actor: str = "aerobike.bot") -> None:
        self._odoo = odoo
        self._audit = audit or (lambda kind, detail: None)
        self.actor = actor

    # ---- reads ----
    def read(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        if method not in READ_METHODS or model not in READ_MODELS:
            self._block(model, method, "not an allowed read")
        return self._odoo.execute(model, method, *args, **kwargs)

    def search_read(self, model: str, domain: list, fields: list[str],
                    **kwargs: Any) -> list[dict[str, Any]]:
        return self.read(model, "search_read", domain, fields=fields, **kwargs)

    # ---- writes ----
    def create_draft(self, model: str, vals: dict[str, Any]) -> int:
        if model not in DRAFT_CREATE_MODELS:
            self._block(model, "create", "model is not a draft-order model")
        if vals.get("state", "draft") != "draft":
            self._block(model, "create", "only draft records may be created")
        if not str(vals.get("origin", "")).startswith(ORIGIN_PREFIX):
            self._block(model, "create", "origin must carry the planning run id")
        rec_id = self._odoo.execute(model, "create", vals)
        self._audit("ODOO_DRAFT_CREATED", {"model": model, "id": rec_id,
                                           "origin": vals["origin"], "actor": self.actor})
        return rec_id

    def set_orderpoint(self, orderpoint_id: int | None, vals: dict[str, Any]) -> int:
        allowed = ORDERPOINT_FIELDS if orderpoint_id else ORDERPOINT_CREATE_FIELDS
        extra = set(vals) - allowed
        if extra:
            self._block("stock.warehouse.orderpoint", "write", f"fields not allowed: {sorted(extra)}")
        if vals.get("product_min_qty", 0) < 0 or vals.get("product_max_qty", 0) < 0:
            self._block("stock.warehouse.orderpoint", "write", "negative min/max")
        if orderpoint_id:
            self._odoo.execute("stock.warehouse.orderpoint", "write", [orderpoint_id], vals)
        else:
            orderpoint_id = self._odoo.execute("stock.warehouse.orderpoint", "create", vals)
        self._audit("ODOO_ORDERPOINT_SET", {"id": orderpoint_id, **vals, "actor": self.actor})
        return orderpoint_id

    def call(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        """Generic entry: reads pass through, everything else is refused."""
        if method in READ_METHODS:
            return self.read(model, method, *args, **kwargs)
        self._block(model, method, "write method not on the allowlist")

    def _block(self, model: str, method: str, reason: str) -> None:
        self._audit("GUARDRAIL_BLOCKED", {"model": model, "method": method,
                                          "reason": reason, "actor": self.actor})
        raise GuardrailViolation(f"{model}.{method} blocked: {reason}")
