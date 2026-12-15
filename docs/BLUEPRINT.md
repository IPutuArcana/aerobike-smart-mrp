# Aerobike Smart MRP: Business Blueprint

Track C, Dynamic Demand Planning and Smart MRP. Team: Zulaekha Preshanda, Brandon Jaya Susanto,
Nicholas Enfarin, Yan-Jun Lai, I Putu Arcana.

This blueprint describes the business the system serves, every business scenario the system
must handle, what can go wrong, and how each risk is regulated (the rule, who owns it, where it
is enforced in the code, and which test proves it). Aerobike and all its partners are fictional.
All numbers come from the seeded synthetic data (seed 42) and the real runs in `docs/evidence/`.

---

## 1. The company

| Item | Description |
|---|---|
| Company | Aerobike Co., a smart e-bike assembly plant in Taichung, Taiwan |
| Products | AB-CITY (city e-bike, NT$42,000) and AB-TRAIL (trail e-bike, NT$58,000) |
| Customers | Dealers (Taipei Cycle Hub, Kaohsiung Ride Center, Taichung E-Mobility) and the Aerobike online store |
| Volume | About 290 bikes per month in 2026, growing about 1% per month |
| Season | Riding season peaks May to July (up to 1.35x), lowest in January (0.65x) |
| Critical part | Imported 21700 lithium cells (40 per battery pack) from one supplier in Shenzhen |
| ERP | Odoo 17 Community (Sales, Purchase, Inventory, Manufacturing) on PostgreSQL 15 |

**The business problem.** Reorder points were set once a year by hand. They are too low in
summer (stockouts, idle assembly line) and too high in winter (cash tied up in cells and
motors). Lead time from the cell supplier moves between 25 and 45 days, and since September
2026 it has averaged about 40 days. A static rule cannot see either change.

**What the system does.** Every month it forecasts bike demand, explodes the forecast through
the bill of materials, recalculates safety stock and reorder points from real lead-time
history, nets stock, and prepares DRAFT work orders and DRAFT purchase orders for people to
approve. Between planning runs it watches supplier date changes and raises exception cases.
Around this core it connects five divisions (section 4.4): Sales (large orders), Production
(line capacity, work orders at risk), Procurement (shortages, RFQs), Warehouse (short receipts,
cell storage limit) and Finance (monthly budget as a second key, 3-way match, inventory value).

## 2. Products, bill of materials and suppliers

```
AB-CITY (make, 5 days)                    AB-TRAIL (make, 6 days)
 |- FRM-CITY        x1  buy                 |- FRM-TRAIL      x1  buy
 |- BAT-PACK-36V    x1  make (shared) ----  |- BAT-PACK-36V   x1  make (shared)
 |   |- LI-CELL-21700 x40 buy, CRITICAL     |- MOT-MID-500    x1  buy
 |   |- BMS-10S       x1  buy               |- CTRL-36V       x1  buy (shared)
 |- MOT-HUB-250     x1  buy                 |- WHL-SET        x1  buy (shared)
 |- CTRL-36V        x1  buy (shared)
 |- WHL-SET         x1  buy (shared)
```

| Supplier | Country | Parts | Lead time (mean +- sd) | MOQ |
|---|---|---|---|---|
| Shenzhen VoltCell Co. | CN | LI-CELL-21700 | 30 +- 6 days, about 40 since Sep 2026 | 2,000 |
| Hsinchu PowerLogic Ltd. | TW | BMS-10S, CTRL-36V | 14 +- 2.5 days | 50 |
| Kaohsiung Drive Systems | TW | MOT-HUB-250, MOT-MID-500 | 21 +- 4 days | 20 |
| Taichung Alloy Works | TW | FRM-CITY, FRM-TRAIL | 10 +- 1.5 days | 20 |
| Changhua Wheel Co. | TW | WHL-SET | 7 +- 1 days | 30 |

Three levels, three shared items (battery pack, controller, wheel set). One battery pack
needs 40 cells, so a 10% forecast error on bikes is a 10% error on about 13,000 cells a month.

## 3. People and roles

| Role | Odoo group | Can do | Cannot do |
|---|---|---|---|
| Sales Manager (tsai.sales) and sales staff | Sales / User | Enter and confirm sale orders (the demand history); follow DEMAND_SPIKE cases on their orders | Approve their own large order into the production plan; change stock or planning parameters |
| Production Planner (wang.planner) | Manufacturing / User | Review planning results, decide PARAM_JUMP, CAPACITY and DEMAND_SPIKE cases, confirm or cancel draft work orders | Approve supplier-shortage spending |
| Buyer (lin.buyer) | Purchase / User | Enter supplier notices (date changes), prepare RFQs | Approve exception cases, confirm orders above limit |
| Procurement Manager (chen.manager) | Purchase / Administrator | Approve or reject shortage cases and emergency RFQs, confirm POs | Change the planning code or audit log |
| Warehouse Manager (lee.warehouse) and staff | Inventory / User (manager: Inventory / Administrator) | Receive goods, inventory adjustments; decide SHORT_RECEIPT and STORAGE_LIMIT cases | Change BOMs or suppliers; approve purchases |
| Finance Manager (huang.finance) | Invoicing / Billing Administrator | Second key on purchases over the monthly budget (BUDGET_OVERRUN); decide 3-way match exceptions (MATCH_EXCEPTION); post and pay vendor bills in Odoo | Create purchase orders; planning decisions |
| IT / data steward | Settings | Run the system, fix master data, manage users | Business approvals |
| Planning bot (aerobike.bot) | Technical user with Purchase / User, MRP / User, Inventory / User | Read planning models, write orderpoint min/max, create DRAFT orders | Confirm, cancel or delete anything (blocked in code and by Odoo groups) |
| AI agent (Gemini) | none (acts only through the bot's gateway) | Choose tools, flag, summarize, explain | Set quantities, prices, suppliers; approve anything |

**Segregation of duties.** The person who enters a supplier notice (Buyer) is not the person
who approves the spending (Procurement Manager). The Procurement Manager cannot approve the
budget overrun of their own emergency purchase: that is Finance's key. Sales cannot accept its
own large order into the production plan: that is the Production Planner's decision. The
Warehouse confirms what physically arrived, and Finance pays only what was received (3-way
match). The system that recommends (bot and AI) never approves. Draft orders are confirmed in
Odoo by a human.

## 4. End-to-end business processes

### 4.1 Monthly planning cycle (Plan to Produce), 1st working day of the month

| # | Step | Who | Odoo data | Output |
|---|---|---|---|---|
| 1 | Read a consistent snapshot | Bot | sale.order(.line), stock.move, purchase.order(.line), stock.quant, mrp.bom(.line), product.supplierinfo, stock.warehouse.orderpoint | Snapshot with source ids |
| 2 | Data quality gate (six dimensions) | Bot | same | BLOCKED, item blocks, or pass |
| 3 | Forecast next month per bike (Prophet vs 3 baselines, 30/6 backtest) | Bot | monthly demand | D_next and sigma per bike |
| 4 | Explode demand through the BOM | Bot | mrp.bom | D_next and sigma per item |
| 5 | Lead time from history (receipt date minus PO approval) | Bot | purchase.order.date_approve, stock.move.date | L and sigma_L per item |
| 6 | SS, ROP, Target; change control | Bot | writes stock.warehouse.orderpoint min/max | APPLIED or PENDING_REVIEW |
| 7 | Netting | Bot | stock.quant, open purchase lines | Order quantity per item |
| 8 | Draft orders | AI agent through the gateway | creates draft mrp.production and draft purchase.order | Drafts with origin = run id |
| 9 | Review and confirm | Planner (MOs), Procurement Manager (POs) | Odoo UI | Confirmed orders |

### 4.2 Supplier delay (event to response), any day

| # | Step | Who |
|---|---|---|
| 1 | Supplier tells the buyer the cells will be late; buyer updates the PO line date and the supplier lead time in Odoo | Buyer |
| 2 | System detects the date change (event id = PO line + new date) | Bot |
| 3 | Re-reads current stock and open receipts from Odoo (never a cache) | Bot |
| 4 | Shortage rule: Available < d x L_new + SS | Bot |
| 5 | Opens a case READY_FOR_REVIEW (or NEEDS_VERIFICATION if data is missing) | Bot |
| 6 | Gemini writes a 3-sentence explanation from the evidence, with sources | AI (advice) |
| 7 | Approve, reject or request information | Procurement Manager |
| 8 | Re-check with fresh data, then one draft RFQ, or close if the shortage is gone | Bot |
| 9 | Confirm the RFQ in Odoo | Procurement Manager |

### 4.3 Order to Cash and Procure to Pay touchpoints

Confirmed sale orders and their deliveries (stock.move to customers) are the demand history.
Confirmed purchase orders and their receipts are the lead-time history and the incoming
supply. Draft vendor bills are read for the 3-way match. The system never posts invoices or
payments; Finance keeps the vendor bill and payment steps of P2P in Odoo.

### 4.4 Cross-division integration (one event, several divisions)

Every division has its own rule, its own case kind and its own approver, and the cases hand
work to each other. All rules run in `python -m aerobike.cli events`; code in
`aerobike/divisions/`.

| Division | Trigger in Odoo | Rule (deterministic) | Case and owner | Hands off to |
|---|---|---|---|---|
| Sales | A confirmed sale order this month | One order line > 25% of the bike's monthly forecast is not in the forecast | DEMAND_SPIKE, Production Planner (Critical if the line or a part cannot cope) | Production: line load = forecast + order vs capacity; Procurement: BOM explosion of the order vs stock above ROP |
| Production | Every planning run | Bikes planned this month > 360 (one shared line, 18/day x 20 days) | CAPACITY, Production Planner | Sales (move dates) if the planner cuts the plan |
| Production | A supplier shortage case | Walk the BOM upwards and list open work orders that need the part | Part of the SUPPLIER_SHORTAGE evidence | Procurement Manager sees which bikes stop |
| Procurement | Supplier date change (Week 10) | Available < d x L_new + SS | SUPPLIER_SHORTAGE, Procurement Manager | Finance if over budget; Warehouse if the room limit is passed |
| Finance | An approved emergency RFQ or a planning draft | Committed spend this month (open plan drafts + POs confirmed this month) + new value > NT$3.5M | BUDGET_OVERRUN, Finance Manager (second key); the RFQ waits | Procurement: approved -> RFQ created; rejected -> case back to NEEDS_VERIFICATION |
| Warehouse | Emergency RFQ created | Stock + all open receipts + new order > 30,000 cells (fire-code room limit) | STORAGE_LIMIT, Warehouse Manager | Procurement: stagger deliveries |
| Warehouse | A supplier receipt this month | Received more than 2% below the PO line | SHORT_RECEIPT, Warehouse Manager | Procurement re-checks at once without the missing quantity; a shortage opens SUPPLIER_SHORTAGE |
| Finance | A draft vendor bill | 3-way match: billed <= received, billed <= ordered, price within 2% of the PO | MATCH_EXCEPTION, Finance Manager | Supplier corrects the bill; payment held |
| Warehouse | Every planning run | Cell Target capped at the room limit (never below ROP) | none (recorded in lineage as storage_cap) | Procurement orders less |

**End-to-end story in the demo (one month, 1 Dec 2026).** Sales enters a 120-bike dealer order
-> DEMAND_SPIKE (line load 452 / 360) -> the Planner accepts with overtime. The cell supplier
slips -> SUPPLIER_SHORTAGE (lists the battery-pack and AB-CITY work orders at risk) -> the
Procurement Manager approves -> the RFQ would take committed spend to NT$4.08M -> BUDGET_OVERRUN
-> Finance approves -> one draft RFQ -> the projected cell peak is 36,042 > 30,000 ->
STORAGE_LIMIT -> the Warehouse staggers the delivery. The wheel-set RFQ is confirmed and only
297 of 372 arrive -> SHORT_RECEIPT and a Procurement re-check. The supplier then bills 372 at
+4.5% -> MATCH_EXCEPTION -> Finance holds the payment.

## 5. Planning policy (the regulated numbers)

All values live in `aerobike/config.py`.

| Policy | Rule | Value |
|---|---|---|
| Service level | Z for 95% cycle service level | 1.65 |
| Safety stock | SS = Z x sqrt(L x sigma_d^2 + d^2 x sigma_L^2) | per item |
| Reorder point | ROP = d x L + SS | Odoo orderpoint min |
| Target | Target = ROP + D_next (lead time plus one monthly cycle) | Odoo orderpoint max |
| Order | if Available < ROP: max(Target - Available, MOQ) | per item |
| Severity | Critical if Available < d x L; Warning if below ROP only | |
| Forecast acceptance | best model MAPE on last 6 months must be <= 25%, otherwise keep last parameters | 25% |
| Parameter change control | ROP moving more than 60% from the current Odoo min needs the planner | 60% |
| Draft value limit | a draft RFQ above this value is flagged to a human, not created | NT$2,500,000 |
| Data freshness | no drafts from a snapshot older than this | 24 hours |
| Agent step limit | maximum tool calls per run | 40 |
| Lead-time window | receipts used for lead-time statistics | last 12 months |

**5b. Cross-division policy** (also in `aerobike/config.py`)

| Division | Policy | Value |
|---|---|---|
| Sales | Large order: one line above this share of the bike's monthly forecast | 25% |
| Production | Assembly capacity, one shared line | 360 bikes / month |
| Warehouse | Lithium cell room limit (fire code) | 30,000 cells |
| Warehouse | Short receipt tolerance | 2% below the PO line |
| Finance | Monthly purchasing budget (plan drafts + POs confirmed this month) | NT$3,500,000 |
| Finance | Price variance in the 3-way match | 2% |

**Why Target is not D_next + SS (change from the proposal).** For cells, d x L is already about
one month of demand. With L = 40 days, D_next + SS is below the ROP, so the order would be
negative. Target = ROP + D_next covers the lead time plus one planning cycle.

## 6. Master data, ownership and single source of truth (Week 13)

| Entity | Type | Odoo model | Business key | Owner (accountable) | Steward (maintains) | Quality rules enforced |
|---|---|---|---|---|---|---|
| Product | Master | product.product | default_code (unique) | Production Planner | IT / data steward | unique code, active, has BOM or supplier |
| Bill of materials | Master | mrp.bom, mrp.bom.line | product + version | Production Planner | Engineering | qty > 0, no cycles, every line references an existing product |
| Supplier and price | Master | res.partner, product.supplierinfo | partner id + product | Procurement Manager | Buyer | supplier exists for every bought part, delay >= 0, MOQ >= 1 |
| Reorder rule | Master (parameter) | stock.warehouse.orderpoint | product + location | Production Planner | Planning bot | min >= 0, max >= min, trigger = manual |
| Sale order | Transaction | sale.order(.line) | order name | Sales manager | Sales staff | history continuous to last month |
| Purchase order | Transaction | purchase.order(.line) | PO name | Procurement Manager | Buyer | receipt date >= approval date |
| Stock | Transaction state | stock.quant, stock.move | product + location | Warehouse manager | Warehouse staff | not negative, reserved <= on hand, sales match depletion |
| Planning run, case, audit | System records | planning store (SQLite) | run_id, case_key, event_id | Production Planner / Procurement Manager | IT | constraints in section 9 |

**Single source of truth.** Odoo owns products, BOMs, suppliers, stock and orders. The planning
store owns only what Odoo has no place for: why a number was recommended (lineage), exception
cases, approvals and the audit trail. The system re-reads Odoo before any consequential action
and never keeps an editable copy of stock.

## 7. Business scenarios the system must handle

Each scenario has a test in `tests/` and most are shown in `docs/evidence/`.

| # | Scenario | What happens | Expected response | Evidence / test |
|---|---|---|---|---|
| S1 | Normal month | Stock above ROP for most parts | No order, no alert for those items | plan table: BMS-10S, FRM-CITY OK |
| S2 | Shortage at planning time | Controller stock 150, ROP 223 | Draft RFQ 405 units, Critical case for review | demo log step 2 |
| S3 | Shared part | Battery pack used by both bikes | Demand added up across parents (332/month) | test_explode_multi_level_with_shared_parts |
| S4 | Multi-level part | Cells sit two levels below the bike | 40 x pack demand = 13,280 cells/month | same test |
| S5 | Season change | December is low season | Lower D_next, ROP recalculated instead of last year's static value | plan table vs static orderpoints |
| S6 | Outdated static parameters | Static cell min 12,000 vs new ROP 21,152 (+76%) | Not written blindly: PARAM_JUMP case for the planner | test_pipeline_writes_params_and_lineage |
| S7 | Supplier delay (Brandon's case) | 12,600 cells pushed to 15 Jan, lead time 30 -> 40 | Critical case, shortage 14,441, manager approves, one draft RFQ | demo log step 3-5 |
| S8 | Delay that does not matter | PO moved but still inside the window | CHECK_OK, no case | test_normal_change_inside_window_is_check_ok |
| S9 | Exactly at the threshold | Available = Required | No case; one unit less is a case | test_boundary_equal_and_minus_one |
| S10 | Same event twice | Retry or double click | Second one ignored, one case only | test_duplicate_event_ignored |
| S11 | Stock record missing | Quant deleted or never counted | NEEDS_VERIFICATION, never treated as zero | test_missing_stock_goes_to_verification |
| S12 | Stock arrived after approval | Goods received before the RFQ is made | Re-check closes the case, no RFQ | test_recheck_closes_case_when_stock_arrived |
| S13 | Expensive emergency order | RFQ value above limit | Back to NEEDS_VERIFICATION, no draft | test_value_limit_sends_back_to_human |
| S14 | Forecast unreliable | Best model above 25% MAPE | Keep previous min/max, write nothing, flag | test_pipeline_keeps_previous_params_when_forecast_error_high |
| S15 | Gemini down | Timeout or no key | Forecast and ROP saved; drafts wait; cases still opened | test_ai_unavailable_creates_nothing, test_ai_down_keeps_case |
| S16 | Gemini misbehaves | Unknown tool, invented quantity, SQL text | Refused, audited, nothing written | test_guardrails_stop_a_misbehaving_model |
| S17 | Planning run repeated | Second run before drafts are handled | No second draft on top of an open one | test_no_double_draft_across_runs |
| S18 | Wrong person approves | Buyer tries to approve | Refused, logged as UNAUTHORIZED_ATTEMPT | test_unauthorized_user_cannot_approve |
| S19 | Two approvals at once | Same case, same version | Second decision fails with a conflict | test_concurrent_decisions_second_one_loses |
| S20 | Duplicate product code | Two products share CTRL-36V | Whole run BLOCKED | test_duplicate_business_key_blocks_run |
| S21 | Broken BOM | Cycle or unknown component | Whole run BLOCKED | test_bom_cycle_and_unknown_product_block |
| S22 | Missing supplier | Bought part with no supplierinfo | Item not planned, DATA_QUALITY case | test_item_without_supplier_is_not_planned |
| S23 | Bad receipt date | Receipt before PO approval | Sample rejected from lead-time stats, warning | test_negative_lead_time_rejected_and_reconciliation_reported |
| S24 | Sales and deliveries disagree | Month totals differ more than 2% | Reconciliation warning, nothing overwritten | same test |
| S25 | Stale data | Plan snapshot older than 24 h | Agent refuses to draft | test_stale_plan_cannot_create_drafts |
| S26 | Very large dealer order (Sales) | 120 x AB-TRAIL = 103% of its forecast | DEMAND_SPIKE for the Planner; line load 452 / 360; Sales cannot approve it | test_large_order_opens_demand_spike_for_planner |
| S27 | Normal-size order | 10 bikes | No case | test_normal_size_order_is_not_a_spike |
| S28 | Line over capacity (Production) | Forecast above 360 bikes | CAPACITY case for the Planner | test_planning_records_capacity_and_opens_case_when_over |
| S29 | Emergency RFQ breaks the budget (Finance) | Committed NT$2.7M + NT$1.37M > NT$3.5M | RFQ waits; Finance approves; then one draft RFQ | test_emergency_rfq_over_budget_needs_finance |
| S30 | Finance rejects the spend | Budget case rejected | Shortage case back to NEEDS_VERIFICATION, no RFQ | test_finance_rejection_sends_case_back |
| S31 | Planning draft over budget | Agent asks for an RFQ that would break the budget | BUDGET_OVERRUN instead of a draft | test_agent_draft_over_budget_goes_to_finance |
| S32 | Cell room limit (Warehouse) | Peak 36,042 cells > 30,000 | STORAGE_LIMIT for the Warehouse; Target capped in planning | test_emergency_rfq_over_budget_needs_finance, test_plan_caps_cell_target_at_storage_limit |
| S33 | Short delivery (Warehouse) | 297 of 372 wheel sets arrive | SHORT_RECEIPT; Procurement re-check without the missing 75 | test_short_receipt_opens_case_and_rechecks_procurement |
| S34 | Short delivery of a critical part | 5,000 of 12,600 cells arrive | SHORT_RECEIPT and a SUPPLIER_SHORTAGE for Procurement | test_short_cell_receipt_hands_off_a_supplier_shortage |
| S35 | Bill does not match (Finance) | Billed 372 at +4.5%, received 297 | MATCH_EXCEPTION; payment held | test_bill_mismatch_opens_case_for_finance |
| S36 | Bill matches | Billed = received, price = PO | MATCH_OK, no case | test_bill_that_matches_is_ok |

## 8. Risk register: what can go wrong and how it is regulated

Likelihood (L) and impact (I) are rated 1 (low) to 3 (high). Control types: P = preventive,
D = detective, C = corrective.

| ID | Risk | Cause | L | I | Control (type) | Owner | Enforced in | Test |
|---|---|---|---|---|---|---|---|---|
| R1 | Stockout of cells stops assembly | supplier delay, lead time rise | 3 | 3 | Event detection + shortage rule (D); SS uses sigma_L (P); emergency RFQ after approval (C) | Procurement Manager | exceptions/events.py, rules.py | test_exception_detected |
| R2 | Excess stock ties up cash | static ROP too high in winter | 2 | 2 | Monthly SS/ROP recalculation (P); Target cap (P) | Production Planner | planning/run.py, inventory.py | test_item_params_rop_and_target |
| R3 | Forecast is wrong | seasonality, promotion, new trend | 3 | 2 | Backtest vs 3 baselines (D); MAPE limit keeps old parameters (C); every draft reviewed (P) | Production Planner | planning/forecast.py | test_forecast_flags_high_error |
| R4 | Parameters jump too far | data error or sudden change | 2 | 3 | Change control above 60% needs planner (P) | Production Planner | planning/run.py | test_pipeline_writes_params_and_lineage |
| R5 | Agent creates a wrong order | LLM hallucination | 2 | 3 | Allowlist tools, no quantity argument, Pydantic validation, drafts only (P); completeness check (D) | IT | agent/tools.py, odoo/gateway.py | test_guardrails_stop_a_misbehaving_model |
| R6 | Agent confirms or cancels orders | prompt injection, bug | 1 | 3 | No confirm/cancel/delete path in gateway; Odoo user without approval rights (P) | IT | odoo/gateway.py | test_gateway_blocks_everything_off_the_allowlist |
| R7 | AI explanation invents facts | LLM hallucination | 2 | 2 | Prompt limited to evidence JSON; sources appended by code; AI note is advice only (P) | Procurement Manager | agent/llm.py | test_explainer_appends_sources |
| R8 | AI service down | outage, quota, no key | 2 | 1 | Deterministic steps still run; drafts wait; AI_UNAVAILABLE logged (C) | IT | agent/graph.py, events.py | test_ai_unavailable_creates_nothing |
| R9 | Duplicate orders | event retry, repeated run | 3 | 3 | processed_event key, UNIQUE case_key, UNIQUE draft per run, open-draft check across runs (P) | IT | store.py, events.py, tools.py | test_duplicate_event_ignored, test_no_double_draft_across_runs |
| R10 | Unauthorized approval | wrong role, shared login | 2 | 3 | Role check per case kind; refusal logged (P, D) | Procurement Manager | exceptions/cases.py | test_unauthorized_user_cannot_approve |
| R11 | Lost update on approvals | two people act at once | 1 | 2 | Optimistic version check (P) | IT | exceptions/cases.py | test_concurrent_decisions_second_one_loses |
| R12 | Action on stale data | cached stock, slow approval | 2 | 3 | Re-read Odoo before acting; 24 h freshness limit (P) | IT | events.py, quality.py, tools.py | test_recheck_closes_case_when_stock_arrived |
| R13 | Missing data treated as zero | empty quant | 2 | 3 | Unknown goes to NEEDS_VERIFICATION (P) | Warehouse manager | quality.py, events.py | test_missing_stock_goes_to_verification |
| R14 | Duplicate master data | two codes for one part | 1 | 3 | Uniqueness check blocks the run (P) | Data steward | quality.py | test_duplicate_business_key_blocks_run |
| R15 | Broken BOM | engineering change error | 1 | 3 | Cycle and reference checks block the run (P) | Production Planner | quality.py, bom.py | test_bom_cycle_and_unknown_product_block |
| R16 | Wrong lead-time data | receipt dated before approval | 2 | 2 | Negative samples rejected and reported (P, D) | Buyer | ingest.py, quality.py | test_negative_lead_time_rejected_and_reconciliation_reported |
| R17 | Systems disagree | sales vs deliveries mismatch | 2 | 2 | Reconciliation warning, no silent overwrite (D) | Data steward | quality.py | same |
| R18 | High-value order slips through | big shortage x unit price | 1 | 3 | Value limit sends to human (P) | Procurement Manager | tools.py, events.py | test_value_limit_flags_instead_of_ordering |
| R19 | Partial update corrupts state | crash mid-way | 1 | 3 | Transactions: case + audit commit together (P) | IT | store.py | test_transaction_is_atomic |
| R20 | Audit trail tampered or lost | edit, delete, rollback | 1 | 3 | Append-only triggers; refusals logged after rollback (P, D) | IT | store.py, cases.py | test_audit_log_is_append_only, test_illegal_transition_blocked |
| R21 | Odoo scheduler orders behind our back | orderpoint trigger auto | 2 | 2 | trigger = manual on every orderpoint (P) | IT | data/loader.py, gateway.py | gateway test (trigger field refused) |
| R22 | Secrets leak | key in code, logs or screenshots | 1 | 3 | Keys from environment only; never printed; errors without arguments (P) | IT | config.py, client.py | review |
| R23 | Model cannot be explained in defense | black box | 2 | 2 | Formulas in plain Python; lineage on every item plan row (P) | Team | planning/*, item_plan.sources_json | test_pipeline_writes_params_and_lineage |
| R24 | Single supplier for cells | concentration risk | 3 | 3 | Not solved by software: business action is to qualify a second supplier; system shows the exposure | Procurement Manager | (business) | |
| R25 | Synthetic data hides real problems | prototype data | 3 | 2 | Stated limitation; retrain on real data before any real use | Team | docs | |
| R26 | A big order is promised that the plant cannot build | Sales does not see capacity | 2 | 3 | Large-order rule, capacity and part impact, Planner decides (P, D) | Production Planner | divisions/sales.py | test_large_order_opens_demand_spike_for_planner |
| R27 | Plan exceeds the assembly line | seasonal peak, spikes | 2 | 2 | Capacity check every run (D) | Production Planner | planning/run.py, divisions/production.py | test_planning_records_capacity_and_opens_case_when_over |
| R28 | Purchasing overspends the month | emergency orders | 2 | 3 | Committed-spend budget, Finance second key (P) | Finance Manager | divisions/finance.py, events.py, agent/tools.py | test_emergency_rfq_over_budget_needs_finance |
| R29 | Paying for goods never received or at the wrong price | supplier error or fraud | 2 | 3 | 3-way match before payment; bot cannot post bills (P, D) | Finance Manager | divisions/finance.py, odoo/gateway.py | test_bill_mismatch_opens_case_for_finance |
| R30 | Partial delivery hides a shortage | backorder counted as supply | 2 | 3 | Short-receipt rule; re-check without the missing quantity (D, C) | Warehouse Manager | divisions/warehouse.py | test_short_cell_receipt_hands_off_a_supplier_shortage |
| R31 | Too many lithium cells stored (fire risk) | big emergency order + open receipts | 1 | 3 | Target cap in planning (P); STORAGE_LIMIT notice (D) | Warehouse Manager | divisions/storage.py | test_plan_caps_cell_target_at_storage_limit |

## 9. Regulation and governance policy

**9.1 Approval matrix**

| Action | Prepared by | Approved by | Limit / rule |
|---|---|---|---|
| Orderpoint min/max change within 60% | Planning bot | automatic, logged | change control |
| Orderpoint change above 60% | Planning bot | Production Planner | PARAM_JUMP case |
| Draft work order | AI agent / bot | Production Planner confirms in Odoo | drafts only |
| Draft RFQ from planning | AI agent / bot | Procurement Manager confirms in Odoo | value <= NT$2.5M else flagged |
| Emergency RFQ from a supplier-shortage case | Bot after approval | Procurement Manager (case) and again in Odoo (PO) | two approvals |
| Data quality fix | Data steward | Owner of the entity (section 6) | DATA_QUALITY case |
| Large dealer order into the plan | Sales | Production Planner | DEMAND_SPIKE case |
| Plan above line capacity | Planning bot | Production Planner | CAPACITY case |
| Purchase that breaks the monthly budget | Procurement / bot | Finance Manager (after the Procurement Manager) | BUDGET_OVERRUN case, two keys |
| Partial delivery | Warehouse staff | Warehouse Manager | SHORT_RECEIPT case |
| Cell storage above the room limit | Bot after an RFQ | Warehouse Manager | STORAGE_LIMIT case |
| Vendor bill that does not match | Supplier / buyer | Finance Manager | MATCH_EXCEPTION case; payment held |

**9.1b Permission matrix (role x action)**

Week 14 update: the Odoo side of this matrix is now implemented and tested. Staff and manager
logins per department, the bot's least-privilege groups, the Odoo-level matrix and the
31 access checks on real Odoo are in [SECURITY.md](SECURITY.md). Rows marked **Odoo** below
are no longer only a target setup.

Legend: **Y** = allowed, **A** = approves / decides, **D** = may create a DRAFT only,
**N** = not allowed. "Enforced by": **Code** = our gateway or case workflow, tested;
**DB** = database trigger or constraint; **Odoo** = Odoo access groups (target setup, see 9.4);
**Policy** = written rule only.

| # | Action | Sales (tsai.sales) | Warehouse (lee.warehouse) | Buyer (lin.buyer) | Planner (wang.planner) | Proc. Manager (chen.manager) | Finance (huang.finance) | IT / data steward | Bot (aerobike.bot) | AI (Gemini) | Enforced by |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Create / confirm sale orders | Y | N | N | N | N | N | N | N | N | Odoo; bot: Code |
| 2 | Enter supplier date change on a PO line | N | N | Y | N | Y | N | N | N | N | Odoo; bot: Code |
| 3 | Receive goods, inventory adjustment | N | Y | N | N | N | N | N | N | N | Odoo; bot: Code |
| 4 | Change product, BOM or supplier master data | N | N | N | N | N | N | Y (owner approves, section 6) | N | N | Odoo; bot: Code |
| 5 | Read planning data (18 allowlisted models) | Y | Y | Y | Y | Y | Y | Y | Y | via tools only | Code |
| 6 | Write orderpoint min/max, change up to 60% | N | N | N | Y | N | N | N | Y (automatic, logged) | N | Code |
| 7 | Orderpoint change above 60% | N | N | N | A | N | N | N | N (opens PARAM_JUMP) | N | Code |
| 8 | Create draft work order (MO) | N | N | N | Y | N | N | N | D (origin AEROBIKE-PLAN) | D (picks the item, not the qty) | Code |
| 9 | Create draft RFQ up to NT$2.5M and within budget | N | N | Y | N | Y | N | N | D (origin AEROBIKE-PLAN) | D (picks the item, not the qty) | Code |
| 10 | Draft RFQ above NT$2.5M | N | N | N | N | A | N | N | N (opens AGENT_FLAG) | N | Code |
| 11 | Draft RFQ that breaks the monthly budget | N | N | N | N | N | A | N | N (opens BUDGET_OVERRUN) | N | Code |
| 12 | Confirm a work order | N | N | N | Y | N | N | N | N | N | Odoo; bot: Code |
| 13 | Confirm a purchase order | N | N | N (above limit) | N | Y | N | N | N | N | Odoo two-step approval; bot: Code |
| 14 | Post or pay a vendor bill | N | N | N | N | N | Y | N | N (read only) | N | Odoo; bot: Code |
| 15 | Cancel, delete or any other write in Odoo | N | N | N | N | N | N | Y (admin) | N | N | Code (GUARDRAIL_BLOCKED) |
| 16 | Decide SUPPLIER_SHORTAGE / PLANNED_SHORTAGE case | N | N | N (UNAUTHORIZED_ATTEMPT) | N | A | N | N | N | N | Code |
| 17 | Decide AGENT_FLAG case | N | N | N | A | A | N | N | N | N | Code |
| 18 | Decide PARAM_JUMP / DATA_QUALITY / CAPACITY / DEMAND_SPIKE case | N (own spike refused) | N | N | A | N | N | N | N | N | Code |
| 19 | Decide SHORT_RECEIPT / STORAGE_LIMIT case | N | A | N | N | N | N | N | N | N | Code |
| 20 | Decide BUDGET_OVERRUN / MATCH_EXCEPTION case | N | N | N | N | N (own spend refused) | A | N | N | N | Code |
| 21 | Execute an approved case (re-check, budget gate, then draft RFQ) | N | N | N | N | N | N | N | Y (only if APPROVED, and Finance approved when over budget) | N | Code |
| 22 | Write the explanation note on a case | N | N | N | N | N | N | N | N | Y (text only, sources listed) | Code |
| 23 | Edit or delete audit log rows | N | N | N | N | N | N | N | N | N | DB triggers |
| 24 | Change planning code or thresholds (config.py) | N | N | N | N | N | N | Y (code review) | N | N | Policy |

Notes:
* "Decide" covers every decision in the case workflow: approve, reject, request_info, verified
  and close. A role either owns a case kind or it does not (`OWNER_ROLES` in
  `aerobike/exceptions/cases.py`). Every refusal is written to the audit log; the demo shows
  three: the Buyer on a shortage, Sales on its own spike, and the Procurement Manager on the
  budget overrun of their own RFQ.
* Rows 5 to 11, 14, 15 and 21 are what the bot and the AI can do, and they are enforced in code
  today (`aerobike/odoo/gateway.py`). A blocked call never reaches Odoo. Vendor bills
  (account.move) are on the read list only.
* Rows 1 to 4, 12 to 14 rely on Odoo groups for humans. Since Week 14 these groups are set up
  by `seed-users` and tested on real Odoo (SECURITY.md); the backend runs as the restricted
  `aerobike.bot`, so the bot rows are enforced twice: by Odoo and by the gateway.
* Row 21: the `act` command is not tied to a named user. It is safe only because it refuses any
  case that is not APPROVED, the approval itself is role-checked, and over budget it waits for
  the Finance case.

**9.2 AI usage policy.** AI recommends, explains and chooses tools; it never approves, never
sets numbers, and never writes outside the gateway. Every AI action is a tool call in the
audit log. AI text carries the source ids it was given. If AI is unavailable the business
continues with deterministic results.

**9.3 Data governance.** The six dimensions are checked before every planning run:
uniqueness, referential integrity, completeness, validity, consistency (reconciliation) and
timeliness. Database constraints protect the planning store even if application code is
bypassed: primary and unique keys, foreign keys, CHECK rules on quantities and states, and an
append-only audit log.

**9.4 Access control (implemented in Week 14).** The planning bot is a technical Odoo user
(`aerobike.bot`) with Purchase / User, Manufacturing / User, Inventory / User, Sales / All
Documents, Accounting / Read-only and one custom group for reorder rules only. Purchase
two-step approval is on, so a PO entered by staff or by the bot waits for a Purchase Manager
even on a direct API call. Purchasing is read-only on vendor bills. `seed-users` sets this up,
`security-check` proves it on real Odoo (31 / 31 checks). Human approvals of cases are checked
by role in the case workflow. Full policy: [SECURITY.md](SECURITY.md).

**9.5 Audit and lineage.** Every planning run records its snapshot time, quality report,
forecast model and metrics, lead-time source POs, incoming POs and the resulting numbers
(`item_plan.sources_json`). Every case keeps its evidence JSON. Every write to Odoo and every
refused action is an audit row (who, what, when, why).

**9.6 Review cadence and KPIs**

| KPI | Definition | Target | Current (prototype) |
|---|---|---|---|
| Forecast accuracy | MAPE on last 6 months, best model | <= 25% | AB-CITY 12.1%, AB-TRAIL 9.9% (seasonal naive; Prophet 13.6% / 11.9%) |
| Draft completeness | requirements drafted or flagged / requirements | 100% | 5 / 5 (Gemini and scripted) |
| Guardrail violations reaching Odoo | blocked calls that reached Odoo | 0 | 0 |
| Duplicate business effects | duplicate cases or drafts from repeated events or runs | 0 | 0 |
| Unauthorized approvals | approvals by a role without rights | 0 | 0 (1 attempt refused in demo) |
| Test pass rate | passing / total automated tests | 100% | see TEST_REPORT.md |
| Sales: large orders reviewed | DEMAND_SPIKE cases decided / opened | 100% | 1 / 1 in demo |
| Production: line utilization | planned bikes / 360 | <= 100% | 92% (332 bikes) before the spike |
| Warehouse: cell room use | cells on hand / 30,000 | <= 100% | 9,000 / 30,000 |
| Warehouse: receipts checked | receipts matched to their PO line | 100% | 1 / 1 in demo |
| Finance: budget used | committed spend / NT$3.5M | <= 100% unless Finance approved | 116% after the approved emergency RFQ |
| Finance: bills paid without a match | bills posted with an open MATCH_EXCEPTION | 0 | 0 (bot cannot post) |
| Inventory value | on hand x standard cost | trend down outside the season | NT$6.67M |

`python -m aerobike.cli kpi` prints these per division.

The Production Planner reviews parameter cases monthly; the Procurement Manager reviews open
shortage cases daily during the riding season.

## 10. Known limitations

* Data is synthetic, so accuracy results show that the pipeline works, not real-world accuracy.
* History is loaded directly as confirmed orders and done moves (no real picking workflow).
* The planning store is SQLite; in production it would be a PostgreSQL schema next to Odoo.
* Every role has an Odoo login (`seed-users`), and `decide` on the Odoo backend logs the approver in and reads the role from Odoo (SECURITY.md, D14). The in-memory backend and the scripted `demo` still take typed names, for practice only.
* The backend runs as the restricted `aerobike.bot` (section 9.4); the demo commands that stand in for people (`sales-order`, `receive`, `bill`) still use admin.
* Netting does not yet count open draft orders as supply; instead the agent refuses to stack a
  second draft on an open one.
* Single-supplier risk for cells (R24) is a business decision, not a software control.
* Division events are detected by polling (`events`), not pushed by Odoo; in production `events`
  would run every 15 minutes and `plan` on the first working day of the month.
* Capacity is one number for the whole line (bikes per month), not per work centre or routing.
* The budget counts our plan drafts and POs confirmed this month; it does not include other
  spending outside purchasing.
* The demo creates the large order, the short receipt and the vendor bill with commands that
  stand in for the people who would type them into Odoo (`sales-order`, `receive`, `bill`).
