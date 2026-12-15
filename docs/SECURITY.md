# Aerobike Smart MRP: Security and Access Policy (Week 14)

This document answers the Week 14 task: define the security policy, choose the sensitive
actions, name who may do and who may approve them, build the permission matrix, implement
it in the ERP configuration, and show evidence. Everything below is implemented and tested
unless the text says "not implemented".

Evidence:
- [evidence/security_check_real_odoo.txt](evidence/security_check_real_odoo.txt): 31 of 31 access checks pass on real Odoo 17
- [evidence/bot_least_privilege_real_odoo.txt](evidence/bot_least_privilege_real_odoo.txt): the planning bot doing its job without admin rights
- Tests: `tests/test_security.py` (9), `tests/test_security_live.py` (2, real Odoo), `tests/test_workflow.py::test_approval_is_bound_to_the_approved_quantity`

## 1. Authentication and authorization

| | Authentication: who are you? | Authorization: what may you do? |
|---|---|---|
| People | One Odoo login per person (`seed-users`). No shared accounts, so every change in Odoo has a name on it. | Odoo access groups per role (section 3), Odoo record rules, Odoo two-step PO approval |
| Planning bot / AI agent | Its own service account `aerobike.bot`; password from the environment | Odoo groups with only what planning needs, plus our gateway allowlist and tool allowlist |
| Case decisions | `decide --user <login>` logs in to Odoo with that person's own password (hidden prompt, or `AEROBIKE_APPROVER_PASSWORD` for a scripted demo); Odoo checks it. A wrong password is refused and logged as `AUTH_FAILED` | The case role is read from the login's Odoo groups, asked as that user (`aerobike/security/identity.py`); IT administrator logins and logins holding two approver roles are refused; then `OWNER_ROLES` per case kind; a wrong role is refused and logged as `UNAUTHORIZED_ATTEMPT` |

Default is deny (a whitelist): a role can do only what its groups grant. Anything not
granted is refused by the Odoo server, not just hidden in the menu.

## 2. Sensitive actions

| # | Sensitive action | Protected resource | Who may do it | Who approves | Potential harm if abused | Control (where enforced) |
|---|---|---|---|---|---|---|
| A1 | Confirm a purchase order (commit money to a supplier) | `purchase.order` | Buyer; bot drafts only | Procurement Manager | Buying from a friend, buying too much, fraud | Odoo two-step approval: every PO by staff or bot goes to "To Approve" (Odoo) |
| A2 | Emergency RFQ after a supplier delay | `purchase.order` + case | Bot, only after approval | Procurement Manager, then Finance if over budget | Overspending, wrong quantity | Case workflow, budget second key, approval bound to the quantity (backend) |
| A3 | Enter or edit a vendor bill | `account.move` | Accounts Payable clerk | Finance Manager posts | One person raising a PO and its bill (fake bill) | Purchasing made read-only on bills (Odoo ACL, finding D11) |
| A4 | Release a supplier payment | `account.payment` | Finance only | Finance Manager | Money leaves the company | Odoo ACL: Billing groups only; no tool for the AI |
| A5 | Pay a bill that does not match PO and receipt | `account.move` | Finance | Finance Manager | Paying for goods never received, or at a higher price | 3-way match opens MATCH_EXCEPTION (backend) |
| A6 | Change min/max (reorder) rules | `stock.warehouse.orderpoint` | Bot, Planner | Planner when ROP moves more than 60% | Stock-outs or excess stock | Gateway allowlist, PARAM_JUMP case, Odoo custom group "Aerobike / Planning Bot" |
| A7 | Change warehouse configuration | `stock.warehouse`, `stock.route` | Warehouse Manager | IT change control | Goods routed to the wrong place | Odoo ACL: staff and bot are refused |
| A8 | Read other people's sales | `sale.order` | Sales Manager (all), sales staff (own only) | n/a | Leaking customer and price data | Odoo record rule "own documents only" |
| A9 | Give a user more rights | `res.users`, groups | IT administrator only | Management | Anyone could make themselves admin | Odoo: Settings group only; bot refused |
| A10 | Change or delete the audit trail | `audit_log` | Nobody | n/a | Hiding fraud or mistakes | SQLite triggers block UPDATE and DELETE |

## 3. Roles: staff and managers per department

| Department | Login | Role | Odoo groups (least privilege) |
|---|---|---|---|
| Sales | `tsai.sales` | Sales Manager | Sales / Administrator |
| Sales | `wu.sales` | Sales staff | Sales / User: Own Documents Only |
| Procurement | `chen.manager` | Procurement Manager | Purchase / Administrator, Inventory / User |
| Procurement | `lin.buyer` | Buyer | Purchase / User, Inventory / User |
| Production | `wang.planner` | Production Planner | Manufacturing / User, Inventory / User |
| Warehouse | `lee.warehouse` | Warehouse Manager | Inventory / Administrator |
| Warehouse | `ho.warehouse` | Warehouse staff | Inventory / User |
| Finance | `huang.finance` | Finance Manager | Invoicing / Billing Administrator |
| Finance | `kao.finance` | Accounts Payable clerk | Invoicing / Billing |
| IT (service) | `aerobike.bot` | Planning bot / AI agent | Purchase / User, Manufacturing / User, Inventory / User, Sales / All Documents, Accounting / Read-only, **Aerobike / Planning Bot** (custom: reorder rules only) |

Created by `python -m aerobike.cli seed-users` (run as admin). Running it again resets each
user's groups to this table, so rights that were added by hand are removed.

Why the bot has a custom group: standard Odoo lets only Inventory Administrator write
reorder rules, and that group can also change warehouses and routes. Instead of making the
bot an Inventory Administrator, we created one group with one right: read, write and create
on `stock.warehouse.orderpoint` (no delete).

## 4. Permission matrix

C = create, R = read, W = edit, A = approve or post, P = pay, own = own records only,
draft = draft only, "-" = refused. "#n" is the check number (row order) in
[evidence/security_check_real_odoo.txt](evidence/security_check_real_odoo.txt); cells
without a number follow from the Odoo groups in section 3 and were not separately tested.

| Resource / action | Sales staff | Sales Mgr | Buyer | Proc. Mgr | Planner | WH staff | WH Mgr | AP clerk | Finance Mgr | Bot / AI |
|---|---|---|---|---|---|---|---|---|---|---|
| Sales orders | C R W own (#2 other's: -) | C R W all (#1) | - | - | - | - | - | - | - | R (#23) |
| Purchase order: create | - | - | C (#4) | C | - | - (#18) | - | - (#13) | - | C draft (#25) |
| Purchase order: confirm | - | - | waits for manager (#5) | A (#6) | - | - | - | - | - | waits for manager (#26) |
| Manufacturing order | - | - | - | - | C R W (#21) | - | - | - | - | C draft |
| Stock levels | - | - | R | R | R | R (#17) | R W | - | - | R |
| Reorder rules (min/max) | - | - | R | R | R | R | R W | - | - | R W (#29) |
| Warehouse configuration | - | - | - | - | - | - (#19) | R W | - | - | - (#30) |
| Vendor bills: read | - (#3) | - | R (#7) | R | - (#22) | - | - | R (#14) | R | R (#24) |
| Vendor bills: enter or edit | - | - | - (#8, #9) | - (#12) | - | - | - | C W (#15) | C W | - |
| Vendor bills: post | - | - | - | - | - | - | - (#20) | A | A | - (#27) |
| Supplier payments | - | - | - (#10, #11) | - | - | - | - | C | R C P (#16) | - (#28) |
| User rights | - | - | - | - | - | - | - | - | - | - (#31) |
| Exception cases: decide | - | - | - | SUPPLIER_SHORTAGE | CAPACITY, DEMAND_SPIKE, PARAM_JUMP | - | SHORT_RECEIPT, STORAGE_LIMIT | - | BUDGET_OVERRUN, MATCH_EXCEPTION | - (opens cases only) |

The lecturer's two examples, both run on real Odoo:
- A procurement staff member tries to read finance records (supplier payments): **refused** (#10). They also cannot enter or edit a vendor bill (#8, #9).
- A finance staff member tries to create a purchase order: **refused** (#13).

## 5. Enforcement: front end and back end

Hiding a button is not security: an API call (or an AI agent with an API key) can still try
the action. So every rule is checked on the server.

| Layer | What it enforces | Where |
|---|---|---|
| Odoo menus and buttons | Users only see menus for their groups | Front end (convenience only) |
| Odoo access rights (ir.model.access) | Which models a group may read, create, edit, delete | Back end (Odoo server) |
| Odoo record rules | Sales staff see only their own orders | Back end (Odoo server) |
| Odoo two-step PO approval | Staff and bot POs wait for a Purchase Manager | Back end (Odoo server) |
| Our gateway allowlist | The bot may only read 18 models and create draft MO/PO and orderpoint values; `button_confirm`, `action_post`, unlink are blocked | Back end (our code) |
| Agent tool allowlist | The AI can call 6 tools; any other name (for example "pay supplier") does not exist and is logged | Back end (our code) |
| Approver login | `decide` authenticates against Odoo; role from Odoo groups (`res.users.has_group` as the logged-in user), not from the typed name | Back end (Odoo server + our code) |
| Case workflow | Only the owner role may decide; optimistic version lock; approval bound to the quantity | Back end (our code + SQLite) |
| SQLite triggers and constraints | Audit log append-only; valid states and quantities only | Database |

The bot's Odoo rights and our gateway overlap on purpose (defense in depth): if the gateway
had a bug, Odoo would still refuse to post a bill, pay a supplier or change user rights.

## 6. AI agent containment

- **Least privilege.** The backend logs in as `aerobike.bot` (`ODOO_USER=aerobike.bot`), not admin. The evidence file shows planning, event detection, the 3-way match and the KPIs all working with these rights, and Odoo refusing the bot when it tried to enter a supplier bill.
- **AI drafts, humans decide.** The agent can only create drafts. Confirming a PO, posting a bill and paying are refused by Odoo for the bot account, and there is no tool for them.
- **Approval is bound to one specific action** (new this week). The Procurement Manager approves an emergency RFQ for a quantity, and the RFQ is created for exactly that quantity. If the fresh re-check before execution needs a quantity more than 1% different (`APPROVAL_QTY_TOLERANCE`), the approval is withdrawn, the case goes back to NEEDS_VERIFICATION with the new number, and a person must approve again. The agent cannot turn an approval for 100 units into 1,000.
- **AI output is untrusted input.** Gemini's explanation is advice text stored on the case; it never changes a number or a state. Quantities come from Python formulas.

## 7. Injection

- **SQL injection.** All SQL uses parameters (`?`), never string building, and there is no text-to-SQL: the AI cannot write queries. Test: the product code `CTRL-36V'; DROP TABLE audit_log; --` is refused and the tables are intact.
- **Prompt injection.** Gemini only receives fields we select (numbers, product codes, dates), not free text such as supplier PDFs or emails. Even if an injected instruction reached the model, it could only call the 6 allowlisted tools with validated arguments. Test: a call to a non-existent `register_supplier_payment` tool is refused and logged as `GUARDRAIL_BLOCKED`.
- **RAG.** Not used, so there is no document store with mixed confidentiality levels (see SLIDE_COMPLIANCE.md).

## 8. Logging policy

We log: who (login), what (event name), which record (case id, Odoo id), when (UTC
timestamp), how the person was identified (`auth: odoo-login`), the outcome, and every refusal (`AUTH_FAILED`, `UNAUTHORIZED_ATTEMPT`, `GUARDRAIL_BLOCKED`,
`ACCESS_CHECK`, `CONCURRENT_UPDATE_REJECTED`, `ILLEGAL_TRANSITION`).

We never log: passwords, API keys or tokens (the Odoo client keeps call arguments out of
error messages), customer names, phone numbers or addresses. Odoo keeps its own change
tracking (who changed which record), which only works because every person has their own
login.

The audit log is append-only (database triggers), so after an incident it shows which
records were touched and by whom.

## 9. Secrets and data protection

- `GEMINI_API_KEY`, `ODOO_PASSWORD` and `AEROBIKE_STAFF_PASSWORD` come from environment variables or the local `.env` file, which is in `.gitignore`. No key or password is in the source code, the docs or the evidence files (checked by searching for them).
- All data is synthetic (fixed random seed). The forecast uses product and quantity only; no customer data is sent to Gemini.
- The demo logins share one password for convenience. In production each person sets their own and Odoo's two-factor login (TOTP) is switched on (not implemented here).

## 10. Incident response

If the bot account or an API key may be compromised:
1. Revoke: change `aerobike.bot`'s password in Odoo (or archive the user) and rotate `GEMINI_API_KEY` in Google AI Studio.
2. Contain: stop the scheduled `plan` and `events` runs. Open drafts stay drafts, because the bot can never confirm or pay.
3. Investigate: read the audit log (`python -m aerobike.cli audit`) and Odoo's change tracking for records created by `aerobike.bot`; cancel suspicious drafts.
4. Restore: run `seed-users` to reset every role to section 3, set new passwords, then `security-check` to prove the rules hold before restarting.

## 11. Findings this week

| ID | Finding | Fix | Evidence |
|---|---|---|---|
| D11 | Standard Odoo 17 gives Purchase users create, edit and delete on journal entries (an ACL from the purchase module, so they can press "Create Bill"). Our first check run showed `lin.buyer` could **enter and edit vendor bills**: one person could raise a PO and its bill. | `seed-users` makes purchasing read-only on `account.move` and `account.move.line`. A module upgrade restores Odoo's default, so `seed-users` must be re-run after one. | Checks #7 to #9 and #12 |
| D12 | `execute_approved` re-computed the RFQ quantity at execution time, so the ordered quantity could differ from the one the manager approved. | Approval bound to the approved quantity with 1% tolerance; otherwise re-approval. | `test_approval_is_bound_to_the_approved_quantity` |
| D14 | Case approvals trusted a typed name: anyone who knew the manager's login could approve in their name. | `decide` logs in to Odoo with the approver's password and takes the role from Odoo; IT admin and dual-role logins refused. | decide_authenticated_real_odoo.txt (buyer, wrong password, IT admin, Finance Manager refused; Procurement Manager approved) |
| D13 | The backend logged in to Odoo as admin. When switched to the bot, Odoo refused the first planning run on reorder rules (only Inventory Administrator may write them). | Custom group with reorder rules only; planning now runs as `aerobike.bot`. | bot_least_privilege_real_odoo.txt |

## 12. Limitations

- `decide` on the Odoo backend authenticates the approver (D14). Two paths still take names without a password: the in-memory backend (practice without Odoo) and the scripted `demo` command, which plays every role in one run. Production: the approval screen would run inside Odoo, using the Odoo session directly.
- Repeated wrong passwords are not rate-limited by our code; we rely on Odoo's login handling and did not test lock-out.
- The demo commands that stand in for people (`sales-order`, `receive`, `bill`) run as admin, because they simulate several people typing in Odoo. The bot's own work (`plan`, `events`, `kpi`, `act`) runs as `aerobike.bot`.
- Two-factor login, password rotation, IP restrictions and a VPN for remote access are recommended but not configured in the prototype.
- One company and one warehouse, so no multi-company record rules were needed.
