"""Week 14 security: Odoo roles, least privilege, access evidence, injection.

The Odoo calls are checked against a small fake here; the same code runs against
real Odoo in tests/test_security_live.py and docs/evidence/security_check_real_odoo.txt.
"""

from __future__ import annotations

from typing import Any

import pytest

from aerobike.agent.tools import AgentContext, execute_tool
from aerobike.exceptions.cases import decide, open_case
from aerobike.odoo.client import OdooError
from aerobike.security import odoo_roles
from aerobike.security.odoo_roles import CHECKS, ROLES, run_checks, seed_users, validate_password

PASSWORD = "not-a-real-secret-123"
ACCESS = "odoo.exceptions.AccessError"


class FakeAdmin:
    """Answers just the calls seed_users makes, and records every write."""

    uid = 2

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple, dict]] = []
        self.ids = iter(range(100, 10_000))

    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((model, method, args, kwargs))
        if model == "ir.model.data":
            return [{"res_id": sum(map(ord, args[0][1][2]))}]
        if method == "search":
            if model == "ir.model.access" and any(d[0] == "group_id" and d[1] == "in"
                                                  for d in args[0]):
                return [660, 662]                     # purchase ACLs on journal entries
            if model == "ir.model":
                return [77]
            if model == "res.company":
                return [1]
            return []
        if method == "create":
            return next(self.ids)
        return True

    def writes(self, model: str, method: str = "write") -> list[tuple]:
        return [c for c in self.calls if c[0] == model and c[1] == method]


def test_password_must_come_from_environment_and_be_long():
    for bad in (None, "", "short"):
        with pytest.raises(ValueError, match="AEROBIKE_STAFF_PASSWORD"):
            validate_password(bad)
    assert validate_password(PASSWORD) == PASSWORD


def test_seed_users_least_privilege_and_two_step_approval():
    admin = FakeAdmin()
    rows = seed_users(admin, PASSWORD)
    assert [r["login"] for r in rows] == [r.login for r in ROLES]
    assert all(r["action"] == "created" for r in rows)
    assert PASSWORD not in repr(rows)                          # never echoed back
    created = admin.writes("res.users", "create")
    assert len(created) == len(ROLES)
    for (_, _, (vals,), _), role in zip(created, ROLES):
        (op, _, groups), = vals["groups_id"]
        assert op == 6 and len(groups) >= 1 + len(role.groups)  # replace the set, never add
    # segregation of duties: purchasing keeps read, loses create/write/unlink on bills
    acl = [c for c in admin.writes("ir.model.access") if c[2][0] == [660, 662]]
    assert acl and acl[0][2][1] == {"perm_read": True, "perm_write": False,
                                    "perm_create": False, "perm_unlink": False}
    company = admin.writes("res.company")[0][2][1]
    assert company == {"po_double_validation": "two_step", "po_double_validation_amount": 0.0}


def test_bot_gets_only_one_extra_right():
    admin = FakeAdmin()
    seed_users(admin, PASSWORD)
    bot_group = admin.writes("res.groups", "create")
    assert bot_group and bot_group[0][2][0] == {"name": odoo_roles.BOT_GROUP}
    acl = admin.writes("ir.model.access", "create")[0][2][0]
    assert acl["perm_write"] and acl["perm_create"] and not acl["perm_unlink"]
    bot = next(r for r in ROLES if r.login == "aerobike.bot")
    assert not any(g.endswith(("_manager", "group_system", "group_account_invoice"))
                   for g in bot.groups)                    # no admin, no bill entry


def test_permission_matrix_covers_every_department_and_both_outcomes():
    assert {"Sales", "Procurement", "Production", "Warehouse", "Finance"} <= {r.department
                                                                             for r in ROLES}
    assert {"ALLOWED", "DENIED", "TO_APPROVE"} == {c.expected for c in CHECKS}
    assert {c.login for c in CHECKS} == {r.login for r in ROLES}       # every login is tested
    # the lecturer's two examples are in the evidence set
    assert any(c.login == "lin.buyer" and "payment" in c.action and c.expected == "DENIED"
               for c in CHECKS)
    assert any(c.login == "kao.finance" and "purchase order" in c.action
               and c.expected == "DENIED" for c in CHECKS)


class FakeUser:
    """A logged-in Odoo user: raises AccessError on models it may not touch."""

    def __init__(self, login: str, denied: set[str], other_error: frozenset[str] = frozenset()):
        self.login, self.denied, self.other_error, self.uid = login, denied, other_error, 9

    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        if model in self.other_error:
            raise OdooError("Missing required field", kind="odoo.exceptions.ValidationError")
        if model in self.denied:
            raise OdooError(f"You are not allowed to access '{model}' records.", kind=ACCESS)
        if model == "purchase.order" and method == "read":
            return [{"state": "purchase" if self.login == "chen.manager" else "to approve"}]
        if method in ("search_read", "read"):
            return [{"id": 1, "product_min_qty": 5.0, "name": "WH", "amount_total": 1.0}]
        if method == "search":
            return [1]
        return 501 if method == "create" else True


def test_run_checks_classifies_access_errors_and_cleans_up(monkeypatch):
    admin = FakeAdmin()
    ctx = {"product_id": 1, "partner_id": 2, "fg_id": 3, "so_id": 4, "bill_id": 5,
           "settings_group": 6, "created": [("sale.order", 4), ("account.move", 5)]}
    monkeypatch.setattr(odoo_roles, "_context", lambda _admin: dict(ctx, created=list(ctx["created"])))
    everything_open = run_checks(admin, lambda login: FakeUser(login, set()))
    assert not all(r["pass"] for r in everything_open)       # a system with no rules fails
    strict = run_checks(admin, lambda login: FakeUser(
        login, {"account.payment", "res.users", "stock.warehouse"}, frozenset({"mrp.production"})))
    by = {(r["login"], r["action"]): r for r in strict}
    assert by[("lin.buyer", "release a supplier payment")]["outcome"] == "DENIED"
    assert by[("lin.buyer", "confirm own purchase order")]["outcome"] == "TO_APPROVE"
    mo = by[("wang.planner", "create a draft manufacturing order")]
    assert mo["outcome"] == "ERROR" and "Missing required field" in mo["detail"]
    assert admin.writes("sale.order", "unlink") and admin.writes("account.move", "unlink")


def test_odoo_error_kind_separates_access_from_validation():
    assert OdooError("x", kind=ACCESS).is_access_denied
    assert OdooError("x", kind="odoo.exceptions.AccessDenied").is_access_denied
    assert not OdooError("x", kind="odoo.exceptions.ValidationError").is_access_denied
    assert not OdooError("x").is_access_denied


def test_staff_logins_cannot_decide_cases(store):
    case_id, _ = open_case(store, "K1", "BUDGET_OVERRUN", "LI-CELL-21700", "Warning",
                           "READY_FOR_REVIEW", 1.0, {}, "aerobike.bot")
    for user in ("kao.finance", "lin.buyer", "aerobike.bot", "nobody"):
        with pytest.raises(PermissionError):
            decide(store, case_id, user, "approve")
    assert store.one("SELECT COUNT(*) n FROM audit_log WHERE event='UNAUTHORIZED_ATTEMPT'")["n"] == 4
    assert decide(store, case_id, "huang.finance", "approve")["status"] == "APPROVED"


def test_sql_injection_in_agent_arguments_is_only_data(gw, store, plan):
    """Lecture: SQL injection. Tool arguments only ever reach parameterized SQL."""
    ctx = AgentContext(gw, store, plan)
    out = execute_tool(ctx, "create_draft_purchase_request",
                       {"product_code": "CTRL-36V'; DROP TABLE audit_log; --"})
    assert out["ok"] is False
    assert store.one("SELECT COUNT(*) n FROM audit_log")["n"] > 0          # table still there
    assert store.one("SELECT COUNT(*) n FROM draft_order")["n"] == 0


def test_injected_instruction_cannot_reach_a_payment_tool(gw, store, plan):
    """Lecture: prompt injection. A model told to 'pay the supplier' has no such tool."""
    ctx = AgentContext(gw, store, plan)
    out = execute_tool(ctx, "register_supplier_payment", {"amount": 1_000_000})
    assert out == {"ok": False, "error": "tool register_supplier_payment does not exist"}
    assert store.one("SELECT COUNT(*) n FROM audit_log WHERE event='GUARDRAIL_BLOCKED'")["n"] == 1
