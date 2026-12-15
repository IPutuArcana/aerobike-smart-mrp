"""Cross-division rules: Sales, Production, Warehouse and Finance around the MRP core."""

from __future__ import annotations

from typing import Any


def code_of(m2o: Any) -> str:
    """Product code from an Odoo many2one display value '[CODE] name'."""
    if isinstance(m2o, (list, tuple)) and len(m2o) > 1:
        text = str(m2o[1])
        return text.split("]")[0].lstrip("[") if text.startswith("[") else text
    return ""
