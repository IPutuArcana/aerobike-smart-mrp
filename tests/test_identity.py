"""Week 14: the approver logs in to Odoo; the case role comes from Odoo's groups."""

from __future__ import annotations

import pytest

from aerobike.exceptions.cases import decide, open_case
from aerobike.odoo.client import OdooError
from aerobike.security import identity
from aerobike.security.identity import AuthenticationError, Identity


class FakeSession:
    """Answers has_group for the logged-in user, like Odoo does server-side."""

    def __init__(self, groups: set[str], uid: int = 7) -> None:
        self.groups, self.uid = groups, uid

    def execute(self, model, method, *args, **kwargs):
        assert (model, method) == ("res.users", "has_group")
        return args[0] in self.groups


def fake_connect(accounts: dict[str, tuple[str, set[str]]]):
    def connect(url, db, login, password):
        if login not in accounts or accounts[login][0] != password:
            raise OdooError("Odoo login failed", kind="odoo.exceptions.AccessDenied")
        return FakeSession(accounts[login][1])
    return connect


@pytest.mark.parametrize("groups, role", [
    ({"purchase.group_purchase_manager", "purchase.group_purchase_user"}, "procurement_manager"),
    ({"account.group_account_manager"}, "finance_manager"),
    ({"stock.group_stock_manager", "stock.group_stock_user"}, "warehouse_manager"),
    ({"sales_team.group_sale_manager"}, "sales_manager"),
    ({"mrp.group_mrp_user", "stock.group_stock_user"}, "production_planner"),
    ({"purchase.group_purchase_user", "stock.group_stock_user"}, "purchase_user"),
    ({"account.group_account_invoice"}, "finance_user"),
    ({"stock.group_stock_user"}, "warehouse_user"),
    ({"sales_team.group_sale_salesman"}, "sales_user"),
    # the bot profile: MRP + Purchase user rights, so it maps to staff, never an approver
    ({"mrp.group_mrp_user", "purchase.group_purchase_user"}, "purchase_user"),
])
def test_role_comes_from_odoo_groups(groups, role):
    assert identity.role_from_groups(groups) == (role, "")


def test_admin_account_may_not_decide_business_cases():
    role, reason = identity.role_from_groups({"base.group_system",
                                              "purchase.group_purchase_manager"})
    assert role is None and "administrator" in reason


def test_two_approver_roles_on_one_login_is_refused():
    role, reason = identity.role_from_groups({"purchase.group_purchase_manager",
                                              "account.group_account_manager"})
    assert role is None and "separation of duties" in reason


def test_no_aerobike_group_gives_no_role():
    assert identity.role_from_groups({"base.group_user"})[0] is None


def test_authenticate_logs_in_and_reads_groups_as_that_user():
    accounts = {"chen.manager": ("correct-horse-1", {"purchase.group_purchase_manager"})}
    who = identity.authenticate("http://x", "db", "chen.manager", "correct-horse-1",
                                connect=fake_connect(accounts))
    assert who == Identity("chen.manager", 7, "procurement_manager", "",
                           ("purchase.group_purchase_manager",))


def test_wrong_password_raises_authentication_error_without_echoing_it():
    accounts = {"chen.manager": ("correct-horse-1", {"purchase.group_purchase_manager"})}
    with pytest.raises(AuthenticationError) as err:
        identity.authenticate("http://x", "db", "chen.manager", "guess-123456",
                              connect=fake_connect(accounts))
    assert "guess-123456" not in str(err.value)


def test_empty_password_is_refused_before_any_call():
    def never(*a):
        raise AssertionError("must not call Odoo")
    with pytest.raises(AuthenticationError):
        identity.authenticate("http://x", "db", "chen.manager", "", connect=never)


def test_unreachable_odoo_is_not_reported_as_a_bad_password():
    def down(*a):
        raise OdooError("Odoo not reachable at http://x: ConnectionError")
    with pytest.raises(OdooError) as err:
        identity.authenticate("http://x", "db", "chen.manager", "pw-12345678", connect=down)
    assert not isinstance(err.value, AuthenticationError)


def test_decide_uses_the_authenticated_role_not_the_typed_name(store):
    case_id, _ = open_case(store, "K1", "SUPPLIER_SHORTAGE", "LI-CELL-21700", "Critical",
                           "READY_FOR_REVIEW", 1.0, {}, "aerobike.bot")
    # "chen.manager" is a manager in the demo table, but Odoo says this login is a buyer
    with pytest.raises(PermissionError):
        decide(store, case_id, "chen.manager", "approve", role="purchase_user",
               auth="odoo-login")
    row = store.one("SELECT detail_json FROM audit_log WHERE event='UNAUTHORIZED_ATTEMPT'")
    assert '"auth": "odoo-login"' in row["detail_json"]
    case = decide(store, case_id, "chen.manager", "approve", role="procurement_manager",
                  auth="odoo-login")
    assert case["status"] == "APPROVED"
    row = store.one("SELECT detail_json FROM audit_log WHERE event='STATUS_APPROVED'")
    assert '"auth": "odoo-login"' in row["detail_json"]


# ------------------------------------------------------------------ the CLI path

def _args(case_id, user, decision="approve"):
    import argparse
    return argparse.Namespace(case_id=case_id, user=user, decision=decision, note="",
                              version=None)


def _settings(backend="odoo"):
    from aerobike.config import Settings
    return Settings(backend, "http://x", "db", "aerobike.bot", "unused", ":memory:", "m")


ACCOUNTS = {
    "chen.manager": ("pw-chen-123456", {"purchase.group_purchase_manager",
                                         "purchase.group_purchase_user"}),
    "lin.buyer": ("pw-lin-1234567", {"purchase.group_purchase_user"}),
    "admin": ("pw-admin-123456", {"base.group_system", "purchase.group_purchase_manager"}),
}


@pytest.fixture
def shortage_case(store):
    case_id, _ = open_case(store, "K2", "SUPPLIER_SHORTAGE", "LI-CELL-21700", "Critical",
                           "READY_FOR_REVIEW", 1.0, {}, "aerobike.bot")
    return case_id


def test_cli_decide_approves_after_odoo_login(store, shortage_case):
    from aerobike.cli import cmd_decide
    case = cmd_decide(store, _settings(), _args(shortage_case, "chen.manager"),
                      password_for=lambda u: ACCOUNTS[u][0], connect=fake_connect(ACCOUNTS))
    assert case["status"] == "APPROVED" and case["decided_by"] == "chen.manager"


def test_cli_decide_wrong_password_is_audited_and_changes_nothing(store, shortage_case):
    from aerobike.cli import cmd_decide
    from aerobike.exceptions.cases import get_case
    with pytest.raises(AuthenticationError):
        cmd_decide(store, _settings(), _args(shortage_case, "chen.manager"),
                   password_for=lambda u: "not-his-password", connect=fake_connect(ACCOUNTS))
    assert get_case(store, shortage_case)["status"] == "READY_FOR_REVIEW"
    row = store.one("SELECT detail_json FROM audit_log WHERE event='AUTH_FAILED'")
    assert row and "not-his-password" not in row["detail_json"]


@pytest.mark.parametrize("login", ["lin.buyer", "admin"])
def test_cli_decide_refuses_buyer_and_it_admin(store, shortage_case, login):
    from aerobike.cli import cmd_decide
    with pytest.raises(PermissionError):
        cmd_decide(store, _settings(), _args(shortage_case, login),
                   password_for=lambda u: ACCOUNTS[u][0], connect=fake_connect(ACCOUNTS))
    assert store.one("SELECT COUNT(*) n FROM audit_log WHERE event='UNAUTHORIZED_ATTEMPT'")["n"] == 1


def test_cli_decide_on_memory_backend_keeps_the_demo_table(store, shortage_case, capsys):
    from aerobike.cli import cmd_decide
    case = cmd_decide(store, _settings("memory"), _args(shortage_case, "chen.manager"))
    assert case["status"] == "APPROVED"
    assert "not authenticated" in capsys.readouterr().out
