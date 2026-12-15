"""Aerobike master data: products, bill of materials and suppliers.

This is the single definition used by the data generator and the Odoo loader.
After loading, Odoo is the system of record (single source of truth) and the
planning code reads master data back from Odoo, not from this file.
All companies and numbers are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass

MAKE = "make"
BUY = "buy"


@dataclass(frozen=True)
class Supplier:
    name: str
    country: str
    lead_mean_days: float
    lead_sd_days: float


@dataclass(frozen=True)
class Product:
    code: str          # Odoo product.product.default_code (business key, unique)
    name: str
    kind: str          # MAKE or BUY
    cost: float        # TWD per unit
    sale_price: float = 0.0
    supplier: str | None = None
    min_qty: float = 1.0   # supplier MOQ (product.supplierinfo.min_qty)
    critical: bool = False


@dataclass(frozen=True)
class BomLine:
    parent: str
    child: str
    qty: float


SUPPLIERS: tuple[Supplier, ...] = (
    Supplier("Shenzhen VoltCell Co.", "CN", 30.0, 6.0),
    Supplier("Hsinchu PowerLogic Ltd.", "TW", 14.0, 2.5),
    Supplier("Kaohsiung Drive Systems", "TW", 21.0, 4.0),
    Supplier("Taichung Alloy Works", "TW", 10.0, 1.5),
    Supplier("Changhua Wheel Co.", "TW", 7.0, 1.0),
)

PRODUCTS: tuple[Product, ...] = (
    Product("AB-CITY", "Aerobike City e-bike", MAKE, 21500, 42000),
    Product("AB-TRAIL", "Aerobike Trail e-bike", MAKE, 29800, 58000),
    Product("BAT-PACK-36V", "Battery pack 36V 14Ah", MAKE, 4800),
    Product("LI-CELL-21700", "Lithium cell 21700 (imported)", BUY, 95,
            supplier="Shenzhen VoltCell Co.", min_qty=2000, critical=True),
    Product("BMS-10S", "Battery management board 10S", BUY, 650,
            supplier="Hsinchu PowerLogic Ltd.", min_qty=50),
    Product("CTRL-36V", "Motor controller 36V", BUY, 1500,
            supplier="Hsinchu PowerLogic Ltd.", min_qty=50),
    Product("MOT-HUB-250", "Hub motor 250W", BUY, 4200,
            supplier="Kaohsiung Drive Systems", min_qty=20),
    Product("MOT-MID-500", "Mid-drive motor 500W", BUY, 7800,
            supplier="Kaohsiung Drive Systems", min_qty=20),
    Product("FRM-CITY", "City frame, alloy", BUY, 3500,
            supplier="Taichung Alloy Works", min_qty=20),
    Product("FRM-TRAIL", "Trail frame, alloy", BUY, 4600,
            supplier="Taichung Alloy Works", min_qty=20),
    Product("WHL-SET", "Wheel set, 27.5 in", BUY, 2200,
            supplier="Changhua Wheel Co.", min_qty=30),
)

BOM: tuple[BomLine, ...] = (
    BomLine("AB-CITY", "FRM-CITY", 1),
    BomLine("AB-CITY", "BAT-PACK-36V", 1),
    BomLine("AB-CITY", "MOT-HUB-250", 1),
    BomLine("AB-CITY", "CTRL-36V", 1),
    BomLine("AB-CITY", "WHL-SET", 1),
    BomLine("AB-TRAIL", "FRM-TRAIL", 1),
    BomLine("AB-TRAIL", "BAT-PACK-36V", 1),
    BomLine("AB-TRAIL", "MOT-MID-500", 1),
    BomLine("AB-TRAIL", "CTRL-36V", 1),
    BomLine("AB-TRAIL", "WHL-SET", 1),
    BomLine("BAT-PACK-36V", "LI-CELL-21700", 40),
    BomLine("BAT-PACK-36V", "BMS-10S", 1),
)

FINISHED_GOODS: tuple[str, ...] = ("AB-CITY", "AB-TRAIL")

# Base monthly demand and seasonality used only by the synthetic generator.
BASE_MONTHLY_DEMAND: dict[str, float] = {"AB-CITY": 180.0, "AB-TRAIL": 110.0}
SEASONALITY: tuple[float, ...] = (   # Jan..Dec, riding season peaks in summer
    0.65, 0.70, 0.95, 1.10, 1.25, 1.35, 1.30, 1.20, 1.05, 0.90, 0.80, 0.75,
)


def product_by_code() -> dict[str, Product]:
    return {p.code: p for p in PRODUCTS}


def supplier_by_name() -> dict[str, Supplier]:
    return {s.name: s for s in SUPPLIERS}
