"""Week 8/13 controls: write gateway, database constraints, data quality gate."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from aerobike.governance.quality import StaleDataError, assert_fresh, check_snapshot
from aerobike.governance.store import utc_now
from aerobike.odoo.gateway import GuardrailViolation
from aerobike.planning.ingest import BomRow, LeadSample, take_snapshot
from tests.conftest import events


# ---------- gateway (trust boundary) ----------
@pytest.mark.parametrize("call", [
    lambda gw: gw.call("purchase.order", "button_confirm", [1]),
    lambda gw: gw.call("purchase.order", "unlink", [1]),
    lambda gw: gw.call("res.partner", "write", [1], {"name": "x"}),
    lambda gw: gw.read("res.users", "search_read", []),
    lambda gw: gw.create_draft("stock.picking", {"origin": "AEROBIKE-PLAN-x"}),
    lambda gw: gw.create_draft("purchase.order", {"origin": "AEROBIKE-PLAN-x", "state": "purchase"}),
    lambda gw: gw.create_draft("purchase.order", {"origin": "manual"}),
    lambda gw: gw.set_orderpoint(1, {"product_min_qty": 5, "trigger": "auto"}),
    lambda gw: gw.set_orderpoint(1, {"product_min_qty": -5}),
])
def test_gateway_blocks_everything_off_the_allowlist(gw, store, odoo, call):
    before = len(odoo.calls)
    with pytest.raises(GuardrailViolation):
        call(gw)
    assert len(odoo.calls) == before                     # never reached Odoo
    assert events(store, "GUARDRAIL_BLOCKED")


def test_gateway_allows_draft_and_audits(gw, store, odoo):
    pid = gw.search_read("product.product", [["default_code", "=", "WHL-SET"]], ["id"])[0]["id"]
    po = gw.create_draft("purchase.order", {"origin": "AEROBIKE-PLAN-test", "partner_id": 1,
                                            "order_line": [(0, 0, {"product_id": pid, "product_qty": 5})]})
    assert odoo.execute("purchase.order", "read", [po], fields=["state"])[0]["state"] == "draft"
    assert events(store, "ODOO_DRAFT_CREATED")
    assert gw.call("product.product", "search_count", []) == 11


# ---------- planning store constraints ----------
def _run(store, run_id="R1"):
    store.conn.execute("INSERT INTO plan_run VALUES (?,?,?,?,?,?)",
                       (run_id, "2026-12-01", utc_now(), "DONE", "{}", utc_now()))


def test_check_constraints_reject_invalid_values(store):
    _run(store)
    bad = ("R1", "X", "buy", 10, 1, -3, 0, 0, 0, 0, 0, 0, 0, 0, "OK", None, "APPLIED", "{}")
    with pytest.raises(sqlite3.IntegrityError):            # negative lead time
        store.conn.execute("INSERT INTO item_plan VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", bad)
    with pytest.raises(sqlite3.IntegrityError):            # unknown state
        store.conn.execute("INSERT INTO exception_case(case_key, kind, product_code, severity, status, "
                           "shortage_qty, evidence_json, created_at, updated_at) VALUES "
                           "('k','K','X','Warning','DONE_BY_AI',0,'{}','t','t')")


def test_foreign_key_and_unique_draft(store):
    with pytest.raises(sqlite3.IntegrityError):            # run does not exist
        store.conn.execute("INSERT INTO draft_order(run_id, code, odoo_model, odoo_id, qty, value_twd, "
                           "created_by, created_at) VALUES ('NOPE','X','purchase.order',1,5,0,'a','t')")
    _run(store)
    sql = ("INSERT INTO draft_order(run_id, code, odoo_model, odoo_id, qty, value_twd, created_by, "
           "created_at) VALUES ('R1','X','purchase.order',1,5,0,'a','t')")
    store.conn.execute(sql)
    with pytest.raises(sqlite3.IntegrityError):            # one agent draft per run and item
        store.conn.execute(sql)


def test_audit_log_is_append_only(store):
    store.audit("u", "E", {"a": 1})
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("UPDATE audit_log SET actor='x'")
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM audit_log")


def test_transaction_is_atomic(store):
    with pytest.raises(RuntimeError):
        with store.transaction():
            store.audit("u", "FIRST", {})
            raise RuntimeError("dependent update failed")
    assert events(store) == []


# ---------- data quality gate ----------
@pytest.fixture
def snap(gw, dataset):
    return take_snapshot(gw, dataset.as_of)


def test_clean_data_passes(snap, gw):
    rep = check_snapshot(snap, gw)
    assert rep.ok and not rep.item_blocks and not rep.warnings


def test_unknown_stock_is_not_zero(snap):
    stock = {k: v for k, v in snap.stock.items() if k != "WHL-SET"}
    rep = check_snapshot(replace(snap, stock=stock))
    assert "WHL-SET" in rep.item_blocks and rep.ok


def test_duplicate_business_key_blocks_run(snap, gw, odoo):
    odoo.execute("product.product", "create", {"name": "dup", "default_code": "CTRL-36V"})
    assert any("Uniqueness" in b for b in check_snapshot(snap, gw).blocking)


def test_bom_cycle_and_unknown_product_block(snap):
    rep = check_snapshot(replace(snap, bom=snap.bom + (BomRow("LI-CELL-21700", "AB-CITY", 1),
                                                       BomRow("AB-CITY", "GHOST", 1))))
    assert any("cycle" in b for b in rep.blocking) or any("unknown" in b for b in rep.blocking)


def test_negative_lead_time_rejected_and_reconciliation_reported(snap):
    samples = dict(snap.lead_samples)
    samples["BMS-10S"] = samples["BMS-10S"] + [LeadSample(9, 9, "2026-05-10 09:00:00",
                                                           "2026-05-07 09:00:00", -3.0)]
    dep = {k: dict(v) for k, v in snap.depletion.items()}
    month = snap.demand["AB-CITY"][-1][0]
    dep["AB-CITY"][month] += 50
    rep = check_snapshot(replace(snap, lead_samples=samples, depletion=dep))
    assert any("before PO approval" in w for w in rep.warnings)
    assert any("Consistency: AB-CITY" in w for w in rep.warnings)


def test_missing_or_stale_sales_history_blocks(snap):
    no_city = {k: v for k, v in snap.demand.items() if k != "AB-CITY"}
    assert not check_snapshot(replace(snap, demand=no_city)).ok
    old = dict(snap.demand)
    old["AB-TRAIL"] = old["AB-TRAIL"][:-3]
    assert any("Timeliness" in b for b in check_snapshot(replace(snap, demand=old)).blocking)


def test_freshness_limit():
    now = datetime.now(timezone.utc)
    assert_fresh((now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"), now)
    with pytest.raises(StaleDataError):
        assert_fresh((now - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%S"), now)
