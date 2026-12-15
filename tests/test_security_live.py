"""Week 14 evidence against a running Odoo 17: Odoo itself refuses forbidden actions.

Skipped unless AEROBIKE_LIVE_ODOO=1 and AEROBIKE_STAFF_PASSWORD are set. It runs
seed-users (idempotent) and the access checks; every record it creates is tagged
AEROBIKE-SECURITY-CHECK and removed again.
"""

from __future__ import annotations

import os

import pytest

from aerobike.config import load_settings
from aerobike.odoo.client import JsonRpcOdoo, OdooError
from aerobike.security.odoo_roles import CHECKS, json_rpc_login, run_checks, seed_users

pytestmark = pytest.mark.skipif(
    os.getenv("AEROBIKE_LIVE_ODOO") != "1" or not os.getenv("AEROBIKE_STAFF_PASSWORD"),
    reason="set AEROBIKE_LIVE_ODOO=1 and AEROBIKE_STAFF_PASSWORD with Odoo running")


@pytest.fixture(scope="module")
def settings():
    return load_settings()


@pytest.fixture(scope="module")
def admin(settings):
    return JsonRpcOdoo(settings.odoo_url, settings.odoo_db, settings.odoo_user,
                       settings.odoo_password)


def test_every_check_matches_the_permission_matrix(admin, settings):
    password = os.environ["AEROBIKE_STAFF_PASSWORD"]
    seed_users(admin, password)
    results = run_checks(admin, json_rpc_login(settings.odoo_url, settings.odoo_db, password))
    failed = [r for r in results if not r["pass"]]
    assert len(results) == len(CHECKS) and failed == []
    assert admin.execute("account.move", "search_count", [["ref", "=", "AEROBIKE-SECURITY-CHECK"]]) == 0


def test_wrong_password_is_not_authenticated(settings):
    with pytest.raises(OdooError, match="login failed"):
        JsonRpcOdoo(settings.odoo_url, settings.odoo_db, "lin.buyer", "wrong-password-123")


@pytest.mark.parametrize("login, role, refusal", [
    ("chen.manager", "procurement_manager", ""),
    ("huang.finance", "finance_manager", ""),
    ("lee.warehouse", "warehouse_manager", ""),
    ("tsai.sales", "sales_manager", ""),
    ("wang.planner", "production_planner", ""),
    ("lin.buyer", "purchase_user", ""),
    ("kao.finance", "finance_user", ""),
    ("aerobike.bot", "purchase_user", ""),
])
def test_approver_role_is_read_from_odoo(settings, login, role, refusal):
    from aerobike.security.identity import authenticate
    who = authenticate(settings.odoo_url, settings.odoo_db, login,
                       os.environ["AEROBIKE_STAFF_PASSWORD"])
    assert (who.role, who.refusal) == (role, refusal)


def test_it_admin_login_may_not_decide(settings):
    from aerobike.security.identity import authenticate
    who = authenticate(settings.odoo_url, settings.odoo_db, settings.odoo_user,
                       settings.odoo_password)
    assert who.role is None and "administrator" in who.refusal
