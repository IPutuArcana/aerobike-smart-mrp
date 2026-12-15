"""Integration tests against a running Odoo 17 (docker compose up -d db odoo).

Skipped unless AEROBIKE_LIVE_ODOO=1. Read-only: they never change Odoo data.
"""

from __future__ import annotations

import os

import pytest

from aerobike.config import load_settings
from aerobike.odoo.client import JsonRpcOdoo, OdooError
from aerobike.odoo.gateway import GuardrailViolation, OdooGateway

pytestmark = pytest.mark.skipif(os.getenv("AEROBIKE_LIVE_ODOO") != "1",
                                reason="set AEROBIKE_LIVE_ODOO=1 with Odoo running")

FIELDS = {
    "stock.move": ["location_usage", "location_dest_usage", "purchase_line_id", "quantity", "date"],
    "mrp.bom": ["produce_delay", "product_tmpl_id"],
    "purchase.order": ["date_approve", "state", "origin"],
    "purchase.order.line": ["date_planned", "product_qty"],
    "stock.warehouse.orderpoint": ["trigger", "product_min_qty", "product_max_qty"],
    "product.supplierinfo": ["delay", "min_qty", "price"],
}


@pytest.fixture(scope="module")
def live():
    s = load_settings()
    return JsonRpcOdoo(s.odoo_url, s.odoo_db, s.odoo_user, s.odoo_password)


def test_fields_used_by_the_pipeline_exist(live):
    for model, fields in FIELDS.items():
        got = live.execute(model, "fields_get", fields, attributes=["type"])
        assert set(fields) <= set(got), model


def test_gateway_reads_and_blocks_on_live_odoo(live):
    gw = OdooGateway(live)
    assert gw.call("product.product", "search_count", []) >= 0
    with pytest.raises(GuardrailViolation):
        gw.call("purchase.order", "button_confirm", [1])


def test_bad_login_and_server_error_are_clean():
    s = load_settings()
    with pytest.raises(OdooError):
        JsonRpcOdoo(s.odoo_url, s.odoo_db, s.odoo_user, "wrong-password")
    with pytest.raises(OdooError):
        JsonRpcOdoo("http://localhost:1", s.odoo_db, s.odoo_user, "x", timeout=2)
