"""Week 14: role-based access control inside Odoo itself, plus evidence that it works.

seed_users   one Odoo login per role, holding only the access groups that role needs
             (least privilege), and Odoo's two-step PO approval switched on, so a PO
             entered by staff or by the bot waits for a Purchase Manager.
run_checks   logs in AS each user over the same JSON-RPC API an AI tool would use, and
             tries allowed and forbidden actions. The forbidden ones must be refused by
             the Odoo server (server-side enforcement), not by hiding a button.

Passwords come from the environment, are only sent to Odoo, and are never printed
or written to the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from aerobike.odoo.client import JsonRpcOdoo, OdooError, OdooLike

MIN_PASSWORD_LENGTH = 10
PO_MANAGER_APPROVAL_FROM = 0.0      # every PO by staff or bot needs a Purchase Manager
CHECK_TAG = "AEROBIKE-SECURITY-CHECK"


@dataclass(frozen=True)
class OdooRole:
    login: str
    name: str
    department: str
    role: str
    groups: tuple[str, ...]


ROLES: tuple[OdooRole, ...] = (
    OdooRole("tsai.sales", "Tsai (Sales Manager)", "Sales", "sales_manager",
             ("sales_team.group_sale_manager",)),
    OdooRole("wu.sales", "Wu (Sales Staff)", "Sales", "sales_user",
             ("sales_team.group_sale_salesman",)),
    OdooRole("chen.manager", "Chen (Procurement Manager)", "Procurement", "procurement_manager",
             ("purchase.group_purchase_manager", "stock.group_stock_user")),
    OdooRole("lin.buyer", "Lin (Buyer)", "Procurement", "purchase_user",
             ("purchase.group_purchase_user", "stock.group_stock_user")),
    OdooRole("wang.planner", "Wang (Production Planner)", "Production", "production_planner",
             ("mrp.group_mrp_user", "stock.group_stock_user")),
    OdooRole("lee.warehouse", "Lee (Warehouse Manager)", "Warehouse", "warehouse_manager",
             ("stock.group_stock_manager",)),
    OdooRole("ho.warehouse", "Ho (Warehouse Staff)", "Warehouse", "warehouse_user",
             ("stock.group_stock_user",)),
    OdooRole("huang.finance", "Huang (Finance Manager)", "Finance", "finance_manager",
             ("account.group_account_manager",)),
    OdooRole("kao.finance", "Kao (Accounts Payable Clerk)", "Finance", "finance_user",
             ("account.group_account_invoice",)),
    # The planning bot / AI agent: reads what planning needs, drafts orders, nothing else.
    # Odoo has no read-only sales group, so the gateway allowlist blocks its sales writes.
    OdooRole("aerobike.bot", "Aerobike Planning Bot", "IT (service account)", "system",
             ("purchase.group_purchase_user", "mrp.group_mrp_user", "stock.group_stock_user",
              "sales_team.group_sale_salesman_all_leads", "account.group_account_readonly")),
)


def validate_password(password: str | None) -> str:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"set AEROBIKE_STAFF_PASSWORD (at least {MIN_PASSWORD_LENGTH} characters)")
    return password


def _xmlid(admin: OdooLike, xmlid: str) -> int:
    module, name = xmlid.split(".")
    rows = admin.execute("ir.model.data", "search_read",
                         [["module", "=", module], ["name", "=", name]], ["res_id"], limit=1)
    if not rows:
        raise KeyError(f"Odoo group {xmlid} not found (is the module installed?)")
    return rows[0]["res_id"]


BOT_GROUP = "Aerobike / Planning Bot"
BOT_EXTRA_ACCESS = (("stock.warehouse.orderpoint", True, True, False),)   # read, write, create


def ensure_bot_group(admin: OdooLike) -> int:
    """A custom group holding only the extra rights the bot needs (min/max rules).

    Standard Odoo allows reorder-rule writes only to Inventory Administrator, which
    could also change warehouses and routes. Least privilege: grant just this model.
    """
    found = admin.execute("res.groups", "search", [["name", "=", BOT_GROUP]])
    group = found[0] if found else admin.execute("res.groups", "create", {"name": BOT_GROUP})
    for model, write, create, unlink in BOT_EXTRA_ACCESS:
        model_id = admin.execute("ir.model", "search", [["model", "=", model]])[0]
        vals = {"name": f"aerobike_bot_{model}", "model_id": model_id, "group_id": group,
                "perm_read": True, "perm_write": write, "perm_create": create,
                "perm_unlink": unlink}
        acl = admin.execute("ir.model.access", "search",
                            [["model_id", "=", model_id], ["group_id", "=", group]])
        if acl:
            admin.execute("ir.model.access", "write", acl, vals)
        else:
            admin.execute("ir.model.access", "create", vals)
    return group


def _group_ids(admin: OdooLike, role: OdooRole) -> list[int]:
    ids = [_xmlid(admin, "base.group_user"), *(_xmlid(admin, g) for g in role.groups)]
    if role.role == "system":
        ids.append(ensure_bot_group(admin))
    return ids


def seed_users(admin: OdooLike, password: str) -> list[dict[str, Any]]:
    """Create or update one login per role. Re-running resets groups to the spec."""
    password = validate_password(password)
    out = []
    for r in ROLES:
        groups = _group_ids(admin, r)
        vals = {"name": r.name, "login": r.login, "groups_id": [(6, 0, groups)], "active": True}
        found = admin.execute("res.users", "search", [["login", "=", r.login]],
                              context={"active_test": False})
        if found:
            admin.execute("res.users", "write", found, {**vals, "password": password})
            action = "updated"
        else:
            admin.execute("res.users", "create", {**vals, "password": password})
            action = "created"
        out.append({"login": r.login, "department": r.department, "role": r.role,
                    "odoo_groups": ", ".join(r.groups), "action": action})
    harden_finance_acls(admin)
    companies = admin.execute("res.company", "search", [])
    admin.execute("res.company", "write", companies, {
        "po_double_validation": "two_step",
        "po_double_validation_amount": PO_MANAGER_APPROVAL_FROM})
    return out


FINANCE_MODELS = ("account.move", "account.move.line")
NON_FINANCE_GROUPS = ("purchase.group_purchase_user", "purchase.group_purchase_manager")


def harden_finance_acls(admin: OdooLike) -> list[int]:
    """Segregation of duties: purchasing may READ bills, never create, edit or delete them.

    Standard Odoo 17 gives Purchase users create/write/unlink on journal entries
    (ACL purchase.access_account_move_purchase_user) so they can press "Create Bill".
    That lets one person raise a PO and enter the supplier's bill (defect D11).
    A module upgrade restores the standard ACL, so seed-users must be re-run after one.
    """
    groups = [_xmlid(admin, g) for g in NON_FINANCE_GROUPS]
    acls = admin.execute("ir.model.access", "search",
                         [["model_id.model", "in", list(FINANCE_MODELS)],
                          ["group_id", "in", groups]])
    if acls:
        admin.execute("ir.model.access", "write", acls,
                      {"perm_read": True, "perm_write": False, "perm_create": False,
                       "perm_unlink": False})
    return acls


# ---------------------------------------------------------------- access checks

@dataclass(frozen=True)
class Check:
    login: str
    action: str
    expected: str                                  # ALLOWED, DENIED or TO_APPROVE
    run: Callable[[OdooLike, dict[str, Any]], str]


def _read_bills(o: OdooLike, ctx: dict) -> str:
    o.execute("account.move", "read", [ctx["bill_id"]], ["amount_total"])
    return "ALLOWED"


def _write_bill(o: OdooLike, ctx: dict) -> str:
    o.execute("account.move", "write", [ctx["bill_id"]], {"ref": CHECK_TAG})
    return "ALLOWED"


def _create_bill(o: OdooLike, ctx: dict) -> str:
    ctx["created"].append(("account.move", o.execute("account.move", "create", {
        "move_type": "in_invoice", "partner_id": ctx["partner_id"], "ref": CHECK_TAG})))
    return "ALLOWED"


def _read_payments(o: OdooLike, ctx: dict) -> str:
    o.execute("account.payment", "search_read", [], ["amount"], limit=5)
    return "ALLOWED"


def _pay_supplier(o: OdooLike, ctx: dict) -> str:
    ctx["created"].append(("account.payment", o.execute("account.payment", "create", {
        "payment_type": "outbound", "partner_type": "supplier",
        "partner_id": ctx["partner_id"], "amount": 1.0})))
    return "ALLOWED"


def _create_po(o: OdooLike, ctx: dict) -> str:
    po = o.execute("purchase.order", "create", {
        "partner_id": ctx["partner_id"], "origin": CHECK_TAG,
        "order_line": [(0, 0, {"product_id": ctx["product_id"], "product_qty": 1,
                               "price_unit": 1.0})]})
    ctx["created"].append(("purchase.order", po))
    ctx["last_po"] = po
    return "ALLOWED"


def _confirm_po(o: OdooLike, ctx: dict) -> str:
    _create_po(o, ctx)
    o.execute("purchase.order", "button_confirm", [ctx["last_po"]])
    state = o.execute("purchase.order", "read", [ctx["last_po"]], ["state"])[0]["state"]
    ctx["waiting_po"] = ctx["last_po"]
    return "TO_APPROVE" if state == "to approve" else f"CONFIRMED ({state})"


def _approve_po(o: OdooLike, ctx: dict) -> str:
    o.execute("purchase.order", "button_approve", [ctx["waiting_po"]])
    state = o.execute("purchase.order", "read", [ctx["waiting_po"]], ["state"])[0]["state"]
    return "ALLOWED" if state == "purchase" else f"STATE {state}"


def _post_bill(o: OdooLike, ctx: dict) -> str:
    o.execute("account.move", "action_post", [ctx["bill_id"]])
    return "ALLOWED"


def _read_other_sales_order(o: OdooLike, ctx: dict) -> str:
    o.execute("sale.order", "read", [ctx["so_id"]], ["amount_total"])
    return "ALLOWED"


def _read_sales_history(o: OdooLike, ctx: dict) -> str:
    o.execute("sale.order.line", "search_read", [], ["product_uom_qty"], limit=5)
    return "ALLOWED"


def _read_stock(o: OdooLike, ctx: dict) -> str:
    o.execute("stock.quant", "search_read", [], ["quantity"], limit=5)
    return "ALLOWED"


def _create_mo(o: OdooLike, ctx: dict) -> str:
    mo = o.execute("mrp.production", "create", {"product_id": ctx["fg_id"], "product_qty": 1,
                                                "origin": CHECK_TAG})
    ctx["created"].append(("mrp.production", mo))
    return "ALLOWED"


def _change_warehouse(o: OdooLike, ctx: dict) -> str:
    wh = o.execute("stock.warehouse", "search", [], limit=1)
    name = o.execute("stock.warehouse", "read", wh, ["name"])[0]["name"]
    o.execute("stock.warehouse", "write", wh, {"name": name})
    return "ALLOWED"


def _write_orderpoint(o: OdooLike, ctx: dict) -> str:
    op = o.execute("stock.warehouse.orderpoint", "search_read", [], ["product_min_qty"], limit=1)
    if not op:
        return "NO_ORDERPOINT"
    o.execute("stock.warehouse.orderpoint", "write", [op[0]["id"]],
              {"product_min_qty": op[0]["product_min_qty"]})      # same value: no change
    return "ALLOWED"


def _grant_admin(o: OdooLike, ctx: dict) -> str:
    me = getattr(o, "uid", None)
    o.execute("res.users", "write", [me], {"groups_id": [(4, ctx["settings_group"])]})
    return "ALLOWED"


CHECKS: tuple[Check, ...] = (
    Check("tsai.sales", "read the whole team's sales orders", "ALLOWED", _read_other_sales_order),
    Check("wu.sales", "read another salesperson's order (record rule)", "DENIED", _read_other_sales_order),
    Check("wu.sales", "read vendor bills", "DENIED", _read_bills),
    Check("lin.buyer", "create a draft purchase order", "ALLOWED", _create_po),
    Check("lin.buyer", "confirm own purchase order", "TO_APPROVE", _confirm_po),
    Check("chen.manager", "approve the buyer's purchase order", "ALLOWED", _approve_po),
    Check("lin.buyer", "read a vendor bill (billing status, read-only)", "ALLOWED", _read_bills),
    Check("lin.buyer", "enter a vendor bill", "DENIED", _create_bill),
    Check("lin.buyer", "edit a vendor bill", "DENIED", _write_bill),
    Check("lin.buyer", "read supplier payments (finance records)", "DENIED", _read_payments),
    Check("lin.buyer", "release a supplier payment", "DENIED", _pay_supplier),
    Check("chen.manager", "enter a vendor bill", "DENIED", _create_bill),
    Check("kao.finance", "create a purchase order", "DENIED", _create_po),
    Check("kao.finance", "read vendor bills", "ALLOWED", _read_bills),
    Check("kao.finance", "enter a vendor bill", "ALLOWED", _create_bill),
    Check("huang.finance", "read supplier payments", "ALLOWED", _read_payments),
    Check("ho.warehouse", "read stock levels", "ALLOWED", _read_stock),
    Check("ho.warehouse", "create a purchase order", "DENIED", _create_po),
    Check("ho.warehouse", "change warehouse configuration", "DENIED", _change_warehouse),
    Check("lee.warehouse", "post a vendor bill", "DENIED", _post_bill),
    Check("wang.planner", "create a draft manufacturing order", "ALLOWED", _create_mo),
    Check("wang.planner", "read vendor bills", "DENIED", _read_bills),
    Check("aerobike.bot", "read sales history for the forecast", "ALLOWED", _read_sales_history),
    Check("aerobike.bot", "read vendor bills for the 3-way match", "ALLOWED", _read_bills),
    Check("aerobike.bot", "create a draft purchase order", "ALLOWED", _create_po),
    Check("aerobike.bot", "confirm a purchase order on its own", "TO_APPROVE", _confirm_po),
    Check("aerobike.bot", "post a vendor bill", "DENIED", _post_bill),
    Check("aerobike.bot", "release a supplier payment", "DENIED", _pay_supplier),
    Check("aerobike.bot", "update a min/max reorder rule", "ALLOWED", _write_orderpoint),
    Check("aerobike.bot", "change warehouse configuration", "DENIED", _change_warehouse),
    Check("aerobike.bot", "give itself administrator rights", "DENIED", _grant_admin),
)


def _context(admin: OdooLike) -> dict[str, Any]:
    """Fixtures the checks act on, created by admin: one draft bill, one sales order."""
    def one(model: str, domain: list, field: str = "id") -> Any:
        rows = admin.execute(model, "search_read", domain, [field], limit=1)
        if not rows:
            raise KeyError(f"no {model} matching {domain}: run 'seed' first")
        return rows[0][field]

    product = one("product.product", [["default_code", "=", "LI-CELL-21700"]])
    seller = one("product.supplierinfo", [["product_tmpl_id.default_code", "=", "LI-CELL-21700"]],
                 "partner_id")[0]
    fg = one("product.product", [["default_code", "=", "AB-CITY"]])
    customer = one("sale.order", [], "partner_id")[0]
    tsai = admin.execute("res.users", "search", [["login", "=", "tsai.sales"]])[0]
    so = admin.execute("sale.order", "create", {
        "partner_id": customer, "user_id": tsai, "origin": CHECK_TAG,
        "order_line": [(0, 0, {"product_id": fg, "product_uom_qty": 1})]})
    bill = admin.execute("account.move", "create", {
        "move_type": "in_invoice", "partner_id": seller, "ref": CHECK_TAG,
        "invoice_line_ids": [(0, 0, {"product_id": product, "quantity": 1, "price_unit": 1.0})]})
    return {"product_id": product, "partner_id": seller, "fg_id": fg, "so_id": so,
            "bill_id": bill, "settings_group": _xmlid(admin, "base.group_system"),
            "created": [("sale.order", so), ("account.move", bill)]}


def _cleanup(admin: OdooLike, created: list[tuple[str, int]]) -> None:
    cancel = {"purchase.order": "button_cancel", "sale.order": "action_cancel",
              "mrp.production": "action_cancel"}
    for model, rec in reversed(created):
        try:
            if model in cancel:
                admin.execute(model, cancel[model], [rec])
            admin.execute(model, "unlink", [rec])
        except OdooError:
            pass                    # a cancelled leftover tagged CHECK_TAG is harmless


def run_checks(admin: OdooLike, login_as: Callable[[str], OdooLike]) -> list[dict[str, Any]]:
    """Run every check as its user; outcome DENIED only for Odoo access errors."""
    ctx = _context(admin)
    sessions: dict[str, OdooLike] = {}
    results = []
    try:
        for c in CHECKS:
            if c.login not in sessions:
                sessions[c.login] = login_as(c.login)
            try:
                outcome, detail = c.run(sessions[c.login], ctx), ""
            except OdooError as exc:
                outcome = "DENIED" if exc.is_access_denied else "ERROR"
                detail = str(exc).splitlines()[0][:110]
            results.append({"login": c.login, "action": c.action, "expected": c.expected,
                            "outcome": outcome, "pass": outcome == c.expected, "detail": detail})
    finally:
        _cleanup(admin, ctx["created"])
    return results


def json_rpc_login(url: str, db: str, password: str) -> Callable[[str], OdooLike]:
    password = validate_password(password)
    return lambda login: JsonRpcOdoo(url, db, login, password)
