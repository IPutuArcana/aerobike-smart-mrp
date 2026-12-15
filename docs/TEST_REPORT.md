# Test report

Run date: 8 December 2026. Environment: Windows 11, Python 3.12, Docker (odoo:17.0, postgres:15),
Gemini model `gemini-3.5-flash-lite` (from the GEMINI_MODEL environment variable).
Raw logs: `docs/evidence/`.

## 1. Summary

| Suite | Where it runs | Result | Log |
|---|---|---|---|
| Unit + integration + end to end | in-memory Odoo stand-in, SQLite `:memory:` | 129 passed, 14 skipped (live tests), coverage 93% | pytest_unit_integration.txt |
| Live Odoo integration | real Odoo 17 over JSON-RPC | 14 passed (3 integration + 2 access checks + 9 approver logins) | pytest_live_odoo.txt |
| Authenticated decisions (Week 14) | real Odoo 17, `decide` with Odoo logins | buyer, wrong password, IT admin and Finance Manager refused and logged; Procurement Manager approved with `auth: odoo-login` | decide_authenticated_real_odoo.txt |
| Week 14 access checks | real Odoo 17, one login per role | 31 / 31 behave as the permission matrix says (Odoo refuses every forbidden action) | security_check_real_odoo.txt |
| Bot least privilege | real Odoo 17 as `aerobike.bot` | plan, events, 3-way match and KPIs work; entering a supplier bill refused by Odoo | bot_least_privilege_real_odoo.txt |
| Cross-division end to end | real Odoo 17 + Gemini, clean database | 5 divisions, 13 cases, 4 refusals of the wrong role, 1 budget second key, 1 bill held; Gemini agent 10 steps, 5 drafts, nothing missing | demo_divisions_real_odoo.txt, audit_log_divisions_real_odoo.txt |
| AI outage on the live run | real Odoo 17, Gemini error mid-run | drafts waited, AI_UNAVAILABLE and AGENT_INCOMPLETE logged, cases still opened (defect D9) | demo_divisions_real_odoo_ai_outage.txt |
| Full scenario (seed, plan, Gemini agent, supplier delay, HITL) | real Odoo 17 + real Gemini | completed, all expected outcomes | demo_real_odoo_gemini.txt, audit_log_real_odoo.txt |

## 2. Test levels (Week 12 slide 7)

| Level | What | Files |
|---|---|---|
| Unit | formulas, BOM explosion, forecast selection, shortage rule | tests/test_planning.py |
| Integration | gateway, database constraints, data quality on a real snapshot | tests/test_governance.py, tests/test_odoo_live.py |
| End to end | event to case to approval to draft; full planning run; agent; CLI demo | tests/test_workflow.py, tests/test_agent_pipeline.py |
| User acceptance | planner and manager review drafts and cases in Odoo | demo log steps 2 and 5, Odoo UI |

## 3. Acceptance criteria (Given / When / Then)

| ID | Given | When | Then (observable evidence) |
|---|---|---|---|
| AC1 | 36 months of sales, stock and PO history in Odoo | the monthly run starts | each item has SS, ROP, Target and order qty in `item_plan`, with source ids in `sources_json`; orderpoint min/max updated unless the change is above 60% |
| AC2 | a requirement list from AC1 | the agent runs | every item with order qty > 0 has exactly one DRAFT MO or RFQ with origin = run id, or a flag case; no other Odoo write |
| AC3 | cell PO of 12,600 due 3 Dec, lead time 30 days | buyer moves it to 15 Jan and lead time to 40 | one Critical case READY_FOR_REVIEW with shortage = required - available and the evidence ids |
| AC4 | the case from AC3 | a Purchase User tries to approve | refused, status unchanged, UNAUTHORIZED_ATTEMPT row |
| AC5 | the case from AC3 | the Procurement Manager approves and the bot executes | fresh re-read, one DRAFT RFQ in Odoo, case RECORDED, decided_by = manager |
| AC6 (Sales -> Production) | a monthly plan with AB-TRAIL forecast 116 | Sales confirms an order of 120 AB-TRAIL | one DEMAND_SPIKE case for the Planner with line load 452 / 360 and the short parts; Sales cannot approve it |
| AC7 (Procurement -> Finance) | the approved case from AC5 and plan drafts worth NT$2.7M | the bot executes | no RFQ yet; BUDGET_OVERRUN case (NT$4.08M > NT$3.5M); the Procurement Manager cannot approve it; after Finance approves, one RFQ and the budget case RECORDED |
| AC8 (Procurement -> Warehouse) | the RFQ from AC7 | it is created | STORAGE_LIMIT case for the Warehouse Manager: peak 36,042 cells > 30,000 |
| AC9 (Warehouse -> Procurement) | the wheel-set RFQ is confirmed | only 297 of 372 arrive | SHORT_RECEIPT case for the Warehouse Manager and a Procurement re-check that ignores the missing 75 |
| AC10 (Warehouse + Purchase -> Finance) | the receipt from AC9 | the supplier bills 372 at +4.5% | MATCH_EXCEPTION for the Finance Manager listing both issues; the bot cannot post the bill |
| AC11 (Week 14 access) | one Odoo login per role from `seed-users` | each login tries its allowed and forbidden actions over JSON-RPC | Odoo refuses all forbidden ones (procurement reading payments, finance creating a PO, bot paying or granting itself admin); a buyer's or the bot's PO waits for a Purchase Manager |
| AC12 (approval bound to action) | a shortage case approved for N units | stock falls before execution, so the re-check needs more than N (+1%) | no RFQ; approval withdrawn, case back to NEEDS_VERIFICATION with the new quantity; after re-approval the RFQ has exactly the new quantity |
| AC13 (authenticated approver) | a shortage case READY_FOR_REVIEW and one Odoo login per role | each login runs `decide` with its own password | only the login Odoo knows as Purchase Manager can approve; a wrong password gives AUTH_FAILED; the IT admin login is refused; no state change on any refusal |

## 4. Five-case matrix (Week 12 slide 8), supplier-delay slice

| # | Case | Input | Expected | Actual | Result |
|---|---|---|---|---|---|
| 1 | Normal | no PO change; or PO moved but still inside the window | no case | no event; CHECK_OK, no case | PASS |
| 2 | Exception | cells moved to 15 Jan, lead time 40 | Critical case, shortage 14,441 | case 8, Critical, 9,000 vs 23,441, shortage 14,441 (real Odoo) | PASS |
| 3 | Boundary | available = required; then required - 1 | no case; then Warning, shortage 1 | CHECK_OK; Warning, shortage 1 | PASS |
| 4 | Duplicate | same event id replayed | ignored, still one case | DUPLICATE_IGNORED, one case (real Odoo) | PASS |
| 5a | Failure: stock record missing | quant deleted | NEEDS_VERIFICATION, not zero | NEEDS_VERIFICATION, "stock is unknown, not zero" | PASS |
| 5b | Failure: Gemini down | explainer raises | case kept, AI_UNAVAILABLE logged | as expected | PASS |
| 5c | Authorization | lin.buyer approves | refused | refused, UNAUTHORIZED_ATTEMPT (real Odoo) | PASS |
| 5d | Concurrency | two decisions on version 1 | second fails | ConflictError, CONCURRENT_UPDATE_REJECTED | PASS |
| 5e | Stale context | stock arrives after approval | no RFQ, case closed | CLOSED_NO_ACTION | PASS |
| 5f | Value limit | RFQ above limit | back to human | NEEDS_VERIFICATION | PASS |

Planning and agent cases (normal month, blocked run, kept parameters, missing supplier, guardrails,
step limit, AI down, double run) are in tests/test_agent_pipeline.py and all pass.

## 5. KPIs (numerator / denominator / unit)

| KPI | Calculation | Value |
|---|---|---|
| Automated test pass rate | 143 passed / 143 run (129 in memory + 14 live) | 100% |
| Code coverage | 2,252 covered statements / 2,420 | 93% |
| Access checks matching the permission matrix (real Odoo) | 31 / 31 | 100% |
| Shortage detection precision (labelled scenarios) | 2 true alerts / 2 alerts (delay case, minus-one boundary) | 100%, n = 4 scenarios |
| Shortage detection recall | 2 detected / 2 true shortages | 100%, n = 4 (small sample) |
| False alarms | 0 alerts / 2 normal scenarios (inside window, equal to threshold) | 0% |
| Agent draft completeness (real Gemini) | 5 drafted / 5 requirements, missing = [] | 100% |
| Agent extra or wrong drafts | 0 / 5 | 0 |
| Guardrail violations reaching Odoo | 0 of 9 blocked call types | 0 |
| Duplicate business effects | 0 extra cases after replay; 0 stacked drafts after a second run | 0 |
| Forecast accuracy (6-month test, chosen model) | AB-CITY 12.1% MAPE, AB-TRAIL 9.9% (seasonal naive); Prophet 13.6% and 11.9% | within 25% limit |
| Event to case latency (processing) | CASE_OPENED 01:04:25.862 minus EVENT_RECEIVED 01:04:25.676 | 0.19 s |
| Case to AI note | 01:04:26.638 minus 01:04:25.862 | 0.78 s |
| Approval to draft RFQ recorded (incl. fresh re-read) | 01:04:26.907 minus 01:04:26.645 | 0.26 s |
| Agent run (10 Gemini tool calls) | AGENT_SUMMARY minus PLAN_RUN_DONE | 9.2 s |

Processing delay is separate from approval delay: in the demo the manager approves at once; in
real use the approval wait is a business KPI (time from READY_FOR_REVIEW to decision).

**Honest note on the forecast.** Prophet did not beat the seasonal naive baseline on the
6-month test for either bike. The system picked the best model as designed, so the planning
numbers use seasonal naive. With 30 training months and a clean yearly pattern, "same month last
year" is hard to beat; Prophet should gain when trend changes or promotions are added as regressors.

## 6. Defect log

| ID | Defect | Severity | How found | Cause | Fix | Retest |
|---|---|---|---|---|---|---|
| D1 | Same supplier event created two cases | High | Week 12 duplicate test (8/9) | no idempotency key | processed_event table + UNIQUE case_key | test_duplicate_event_ignored PASS |
| D2 | A refused transition left no audit row | High | test_illegal_transition_blocked failed | audit written inside the transaction that the refusal rolled back | refusal audits written after rollback (cases.transition) | PASS; also CONCURRENT_UPDATE_REJECTED now kept |
| D3 | Manufacturing lead time not loaded on real Odoo | Medium | live field check | Odoo 17 keeps produce_delay on mrp.bom, not on the product | loader and ingest read mrp.bom.produce_delay | test_fields_used_by_the_pipeline_exist PASS |
| D4 | A second planning run would stack new drafts on open ones | High | second run against real Odoo | uniqueness was per run only | agent checks open drafts in Odoo across runs | test_no_double_draft_across_runs PASS |
| D5 | Order quantity could go negative for long lead times | Medium | design review of proposal formula | Target = D_next + SS is below ROP when L >= 30 days | Target = ROP + D_next | test_item_params_rop_and_target PASS |
| D6 | Expected safety stock in a test was wrong | Low | unit test | hand rounding (172.265 -> 172.27) | test corrected | PASS |
| D7 | Backend container could not create its planning store | Medium | running `plan` inside the backend container | bind-mounted ./var is root-owned; container runs as non-root user | named volume `planning-store` | container planning run DONE, same numbers as local |
| D8 | Demo stopped when the warehouse received goods on a plan RFQ | Medium | in-memory demo run of the new Warehouse step | draft RFQ lines created by the system carried no expected date in the stand-in, so the re-check could not read the open receipt | the person confirming the RFQ sets the expected date (`cli receive`); real Odoo fills it by default | demo and tests PASS |
| D9 | Gemini agent stopped after 4 of about 10 tool calls on the live run | Medium | first real-Odoo run of the division demo (`evidence/demo_divisions_real_odoo_ai_outage.txt`) | Google API returned an error (GoogleAPIError) and the client retried only once | retries raised to 3 (`agent/llm.py`); the controls worked as designed: AI_UNAVAILABLE and AGENT_INCOMPLETE logged, no partial or invented drafts, forecast and ROP kept, cases still opened | rerun on a clean database PASS |
| D10 | Wheel-set stock counted twice after the simulated receipt | Medium | inventory value KPI on real Odoo rose by 2 x 297 wheel sets | Odoo 17 books the quant when a done receipt move is created, and the receive command also adjusted the quant | quant adjustment only on the in-memory stand-in | WH/Stock 85 + 297 = 382 on the rerun |
| D11 | A buyer could enter and edit vendor bills | High | first Week 14 access-check run on real Odoo: `lin.buyer` created and edited a bill | standard Odoo 17 purchase ACL gives Purchase users create/write/unlink on journal entries | `seed-users` sets purchasing to read-only on `account.move` and `account.move.line` | checks #7 to #9 and #12 pass |
| D12 | The RFQ quantity could differ from the approved quantity | High | review against the Week 14 lecture ("approved 100, agent orders 1,000") | `execute_approved` re-computed the quantity at execution time | RFQ uses the approved quantity; more than 1% difference withdraws the approval | `test_approval_is_bound_to_the_approved_quantity` |
| D14 | A case could be approved by typing a manager's name | High | Week 14 review: SECURITY.md section 12 listed it as open | `decide` trusted `--user` | `decide` logs in to Odoo with the approver's password; role from Odoo groups; IT admin and dual-role logins refused | tests/test_identity.py, decide_authenticated_real_odoo.txt |
| D13 | Planning refused when run as the bot instead of admin | Medium | `plan` as `aerobike.bot` on real Odoo | only Inventory Administrator may write reorder rules in standard Odoo | custom group "Aerobike / Planning Bot" with reorder rules only | bot_least_privilege_real_odoo.txt |

## 7. Remaining risks carried to the final defense

* Case decisions on the Odoo backend are authenticated (D14); the in-memory backend and the scripted demo still use typed names. The backend itself runs as the restricted `aerobike.bot` (D13).
* Synthetic data only; accuracy numbers do not transfer to a real company.
* Netting does not count open drafts as supply; the duplicate-draft control covers the main risk.
* Events (supplier date change, large sales order, receipt, vendor bill) are found by polling with `events`, not pushed by Odoo; a scheduler would run it every 15 minutes.
