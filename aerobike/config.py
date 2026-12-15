"""Business policy constants and runtime settings.

Every threshold the system uses lives here, so the blueprint (docs/BLUEPRINT.md)
and the code can be checked against each other in one place.
Secrets are read from environment variables only and are never printed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# ---- Inventory policy (docs/BLUEPRINT.md section 5) ----
SERVICE_LEVEL_Z = 1.65          # 95% cycle service level
DAYS_PER_MONTH = 30

# ---- Forecast policy ----
BACKTEST_MONTHS = 6             # train on first 30 months, test on last 6
FORECAST_MAPE_LIMIT = 0.25      # above this, keep previous parameters and flag

# ---- Change control ----
PARAM_CHANGE_LIMIT = 0.60       # ROP move above +-60% needs planner review
RFQ_VALUE_LIMIT_TWD = 2_500_000 # draft RFQ above this value is flagged, not created
MAX_AGENT_STEPS = 40
STALE_DATA_HOURS = 24           # stock snapshot older than this is not trusted

# ---- Cross-division policy (docs/BLUEPRINT.md section 5b) ----
# Sales
LARGE_ORDER_SHARE = 0.25        # one order line above 25% of the bike's monthly forecast
# Production
ASSEMBLY_CAPACITY_PER_MONTH = 360   # bikes per month, one shared line (18/day x 20 days)
# Warehouse
STORAGE_LIMITS: dict[str, float] = {"LI-CELL-21700": 30_000}   # fire-code limit, cells room
APPROVAL_QTY_TOLERANCE = 0.01   # re-check may differ from the approved qty by 1% (Week 14)
RECEIPT_QTY_TOLERANCE = 0.02    # receipt more than 2% below the PO line is a short receipt
# Finance
MONTHLY_PURCHASE_BUDGET_TWD = 3_500_000   # committed purchasing per calendar month
PRICE_VARIANCE_LIMIT = 0.02     # vendor bill price vs PO price (3-way match)

# ---- Roles (docs/BLUEPRINT.md section 3) ----
ROLE_PROCUREMENT_MANAGER = "procurement_manager"
ROLE_PRODUCTION_PLANNER = "production_planner"
ROLE_PURCHASE_USER = "purchase_user"
ROLE_FINANCE_MANAGER = "finance_manager"
ROLE_WAREHOUSE_MANAGER = "warehouse_manager"
ROLE_SALES_MANAGER = "sales_manager"
ROLE_SALES_USER = "sales_user"
ROLE_WAREHOUSE_USER = "warehouse_user"
ROLE_FINANCE_USER = "finance_user"
ROLE_SYSTEM = "system"

# Demo identities. In Odoo these map to res.users with the matching groups.
USERS: dict[str, str] = {
    "chen.manager": ROLE_PROCUREMENT_MANAGER,
    "wang.planner": ROLE_PRODUCTION_PLANNER,
    "lin.buyer": ROLE_PURCHASE_USER,
    "huang.finance": ROLE_FINANCE_MANAGER,
    "lee.warehouse": ROLE_WAREHOUSE_MANAGER,
    "tsai.sales": ROLE_SALES_MANAGER,
    "wu.sales": ROLE_SALES_USER,              # staff logins (Week 14): they decide no cases
    "ho.warehouse": ROLE_WAREHOUSE_USER,
    "kao.finance": ROLE_FINANCE_USER,
    "aerobike.bot": ROLE_SYSTEM,
}

ORIGIN_PREFIX = "AEROBIKE-PLAN"


@dataclass(frozen=True)
class Settings:
    backend: str
    odoo_url: str
    odoo_db: str
    odoo_user: str
    odoo_password: str
    store_path: str
    gemini_model: str

    @property
    def has_gemini_key(self) -> bool:
        return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def load_settings() -> Settings:
    """Read settings from the environment (see .env.example)."""
    return Settings(
        backend=os.getenv("AEROBIKE_BACKEND", "memory"),
        odoo_url=os.getenv("ODOO_URL", "http://localhost:8069"),
        odoo_db=os.getenv("ODOO_DB", "aerobike"),
        odoo_user=os.getenv("ODOO_USER", "admin"),
        odoo_password=os.getenv("ODOO_PASSWORD", "admin"),
        store_path=os.getenv("AEROBIKE_STORE", "planning_store.sqlite"),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
    )
