# Screenshots for the final report

Taken on 15 Dec 2026 from the running Odoo 17 (database `aerobike`) with headless Edge, each
login in its own browser session. Images 11 to 13 render the CLI output saved in `docs/evidence/`.

| File | What it shows | Report section |
|---|---|---|
| 01_replenishment_minmax_set_by_bot.png | Inventory > Replenishment: min / max per item from the planning run (trigger manual); 8 applied by the bot, 3 held for the planner because they moved more than 60% | 4, 8 |
| 02_draft_mo_created_by_agent.png | Draft work order WH/MO/00001 (253 AB-CITY) created by the agent; a person must press Confirm | 4, 8 |
| 03_rfq_list_drafts_by_agent.png | RFQ list: drafts with origin `AEROBIKE-PLAN-...`, the emergency RFQ from case 9, a PO "To Approve" | 8 |
| 04_rfq_from_approved_case_9.png | Draft RFQ P00292 created only after the Procurement Manager and Finance approved case 9 | 5, 7 |
| 05_buyer_po_waiting_for_manager.png | As `lin.buyer`: the PO they confirmed waits in "To Approve"; no Approve button | 6 |
| 06_manager_sees_approve_button.png | As `chen.manager`: the same PO with "Approve Order" (Odoo two-step approval) | 6 |
| 07_buyer_apps_no_accounting_no_settings.png | As `lin.buyer`: apps menu has no Invoicing, Manufacturing or Settings | 6 |
| 07b_admin_apps_for_comparison.png | As admin: the full apps menu, for comparison | 6 |
| 08_buyer_refused_on_vendor_payments.png | As `lin.buyer`: opening Vendor Payments gives Odoo's "Access Error" (server side) | 6 |
| 09_buyer_vendor_bill_read_only.png | As `lin.buyer`: a vendor bill is visible but read-only (no Confirm, no edit) | 6 |
| 10_staff_logins_per_role.png | Settings > Users: one login per role plus the bot account | 6 |
| 11_cli_cases_and_audit_log.png | `cases` and the last audit rows: 13 cases across five divisions, who decided, refusals | 5, 7, 8 |
| 12_security_check_31_of_31.png | `security-check`: 31 / 31 allowed and forbidden actions behave as the permission matrix says | 6, 10 |
| 13_decide_with_odoo_login.png | `decide` with Odoo logins: buyer, wrong password, IT admin, Finance Manager refused; Procurement Manager approved | 6, 10 |

The PO "To Approve" (P00373) was created by `lin.buyer` for screenshots 03 and 05 to 07 and
deleted afterwards, so it does not count as incoming supply in later planning runs.
