"""Week 14: who is deciding a case? Authenticate against Odoo, take the role from Odoo.

Before this, `decide --user chen.manager` trusted the typed name. Now, on the real
backend, the approver logs in to Odoo with their own password (Odoo checks it), and
the case role is read from the access groups Odoo holds for that login, asked as that
user through `res.users.has_group`, so the answer comes from the server, not the client.

Two extra rules from the Week 14 lecture:
  * an IT administrator account (Settings / Administration) never decides business
    cases: IT runs the system, the business approves (separation of duties);
  * one login holding two approver roles (for example Purchase Manager AND Finance
    Manager) is refused: that person could raise spend and approve the budget alone.

The password is only passed to Odoo; it is never printed, stored or audited.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from aerobike.config import (ROLE_FINANCE_MANAGER, ROLE_FINANCE_USER,
                             ROLE_PROCUREMENT_MANAGER, ROLE_PRODUCTION_PLANNER,
                             ROLE_PURCHASE_USER, ROLE_SALES_MANAGER, ROLE_SALES_USER,
                             ROLE_WAREHOUSE_MANAGER, ROLE_WAREHOUSE_USER)
from aerobike.odoo.client import JsonRpcOdoo, OdooError, OdooLike

ADMIN_GROUP = "base.group_system"
PURCHASE_USER_GROUP = "purchase.group_purchase_user"
PLANNER_GROUP = "mrp.group_mrp_user"
# Odoo group -> case role for the approvers (one per department, see docs/SECURITY.md)
APPROVER_GROUPS: tuple[tuple[str, str], ...] = (
    ("purchase.group_purchase_manager", ROLE_PROCUREMENT_MANAGER),
    ("account.group_account_manager", ROLE_FINANCE_MANAGER),
    ("stock.group_stock_manager", ROLE_WAREHOUSE_MANAGER),
    ("sales_team.group_sale_manager", ROLE_SALES_MANAGER),
)
# staff roles: they can log in, but OWNER_ROLES gives them no case to decide
STAFF_GROUPS: tuple[tuple[str, str], ...] = (
    (PURCHASE_USER_GROUP, ROLE_PURCHASE_USER),
    ("account.group_account_invoice", ROLE_FINANCE_USER),
    ("stock.group_stock_user", ROLE_WAREHOUSE_USER),
    ("sales_team.group_sale_salesman", ROLE_SALES_USER),
)
KNOWN_GROUPS: tuple[str, ...] = tuple(dict.fromkeys(
    [ADMIN_GROUP, PLANNER_GROUP] + [g for g, _ in APPROVER_GROUPS + STAFF_GROUPS]))


class AuthenticationError(PermissionError):
    """Odoo did not accept this login and password."""


@dataclass(frozen=True)
class Identity:
    login: str
    uid: int
    role: str | None
    refusal: str                  # why this login may not decide, "" when it may
    groups: tuple[str, ...]


def role_from_groups(groups: Iterable[str]) -> tuple[str | None, str]:
    """Map Odoo groups to one case role. Returns (role, refusal reason)."""
    held = set(groups)
    if ADMIN_GROUP in held:
        return None, "IT administrator accounts may not decide business cases"
    approvers = [role for group, role in APPROVER_GROUPS if group in held]
    # Manufacturing user without purchasing rights = planner. With purchasing rights
    # too it is the bot's profile (or a buyer), which must not approve.
    if PLANNER_GROUP in held and PURCHASE_USER_GROUP not in held:
        approvers.append(ROLE_PRODUCTION_PLANNER)
    if len(approvers) > 1:
        return None, (f"login holds {' and '.join(approvers)}: separation of duties "
                      "allows one approver role per login")
    if approvers:
        return approvers[0], ""
    for group, role in STAFF_GROUPS:
        if group in held:
            return role, ""
    return None, "no Aerobike role is assigned to this login in Odoo"


def groups_of(session: OdooLike) -> tuple[str, ...]:
    """The known groups the logged-in user holds, as the Odoo server answers."""
    return tuple(g for g in KNOWN_GROUPS if session.execute("res.users", "has_group", g))


def authenticate(url: str, db: str, login: str, password: str,
                 connect: Callable[[str, str, str, str], OdooLike] = JsonRpcOdoo) -> Identity:
    """Log in as the approver. Raises AuthenticationError on a bad login."""
    if not login or not password:
        raise AuthenticationError("login and password are required")
    try:
        session = connect(url, db, login, password)
    except OdooError as exc:
        if exc.is_access_denied:
            raise AuthenticationError(f"Odoo refused the login for {login}") from None
        raise
    held = groups_of(session)
    role, refusal = role_from_groups(held)
    return Identity(login, int(session.uid), role, refusal, held)
