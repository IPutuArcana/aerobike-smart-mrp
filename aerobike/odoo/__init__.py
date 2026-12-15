"""Odoo access: JSON-RPC client, in-memory stand-in, and the write gateway."""

from __future__ import annotations

from typing import Any


def m2o_id(value: Any) -> int | None:
    """Return the id of a many2one value ([id, name], id, or False)."""
    if isinstance(value, (list, tuple)):
        return int(value[0]) if value else None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None
