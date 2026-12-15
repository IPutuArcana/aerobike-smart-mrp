# Final report: what the lecturer asked for, and where our material is

**Status 15 Dec 2026:** a full draft in this order is in [FINAL_REPORT_DRAFT.md](FINAL_REPORT_DRAFT.md). The as-is and to-be BPMN diagrams are in `docs/diagrams/`, the screenshots in `docs/screenshots/`, and `decide` now authenticates the approver against Odoo (D14). The ERD (`docs/diagrams/ERD.png`) and the AI figure (`docs/diagrams/AI_position.png`) are done too. Left for the team: review the draft and rehearse the demo.

Source: class recording of 8 Dec 2026 (Week 14), from about 1:15 to 1:19. The lecturer listed
what he wants to see in the final report and said the test cases double as the final demo.
About three weeks were left at that point.

| # | Section the lecturer asked for | Where our material is | Still to do |
|---|---|---|---|
| 1 | Problem, motivation, objective | BLUEPRINT section 1 ("The business problem", "What the system does") | Write 1 paragraph per item; add 2 to 3 measurable objectives (e.g. stock-out days, MAPE target, approval time) |
| 2 | Current workflow and how AI improves or changes it | BLUEPRINT section 4 (to-be processes), Week 10 process exception map Done: `docs/diagrams/AsIs_workflow.png` and `ToBe_workflow.png` (BPMN 2.0) |
| 3 | System design: database and data flow | ARCHITECTURE (components, trust boundary, 17 Odoo models with PostgreSQL tables, planning store schema), midterm ERD | Done: `docs/diagrams/ERD.png` (crow's foot, Odoo tables + planning store) |
| 4 | How AI is part of the system | BLUEPRINT 9.2; ARCHITECTURE; agent in `aerobike/agent/` (LangGraph + Gemini, 6 tools); Prophet in `planning/forecast.py` | Done: `docs/diagrams/AI_position.png` |
| 5 | Exception detection | BLUEPRINT 4.2, 4.4, 5b and section 7 (36 scenarios); `exceptions/`, `divisions/` | none |
| 6 | Security (implement it) | **SECURITY.md** (this week): sensitive actions, roles, permission matrix, enforcement, AI containment, injection, logging, incident response, evidence | Copy the permission matrix and checks #10 and #13 into the report |
| 7 | Event-driven process | BLUEPRINT 4.2 (supplier delay) and 4.4 (sales order, receipt, bill events); `cli events` | none |
| 8 | System screens, functions, UI | Odoo screens and CLI output in `docs/evidence/` | Done: 14 images in `docs/screenshots/` (index in its README) |
| 9 | Implementation details | README, ARCHITECTURE, code | Short table: module, purpose, size |
| 10 | Test cases (also the demo) | TEST_REPORT AC1 to AC12, five-case matrix, demo script (`cli demo`) | Pick 4 to 5 cases for the live demo (suggested below) |
| 11 | Results and how we evaluate the system | TEST_REPORT section 5 KPIs (MAPE, precision and recall, 31 / 31 access checks, 111 tests, coverage 93%), BLUEPRINT 9.6 | Explain each KPI in one sentence; say the sample is small |
| 12 | Limitations (resources, time, data) | BLUEPRINT section 10, SECURITY.md section 12, TEST_REPORT section 7 | none |
| 13 | Discussion: what we would do with more resources or budget | partly in BLUEPRINT section 10 | Drafted in FINAL_REPORT_DRAFT.md section 13 |

Security part, as the lecturer phrased it (1:17 to 1:19 in the recording):

| He asked | Our answer |
|---|---|
| Which sensitive actions need protection? | SECURITY.md section 2 (A1 to A10) |
| What are the access policies: who can do what? | SECURITY.md sections 3 and 4 |
| Separation of duties? | Staff create, manager approves (Odoo two-step), Finance pays; buyers cannot enter bills (D11) |
| How is it enforced, front end and back end? | SECURITY.md section 5 |
| Is there evidence, e.g. procurement staff reading finance records is denied? | evidence/security_check_real_odoo.txt checks #10 (procurement reads payments: denied) and #13 (finance creates a PO: denied) |

Suggested live demo cases (each about 1 minute; reset Odoo first, see README):
1. Planning run as the bot: forecast, SS/ROP, the agent drafts, min/max visible in Odoo.
2. Supplier delay: shortage case; the Buyer is refused; the Procurement Manager approves.
3. Finance second key: the emergency RFQ waits for Finance; the Procurement Manager cannot approve the budget case.
4. Security: the `security-check` table, then log in as `lin.buyer` in a private window and try to open supplier payments.
5. Bill mismatch: the 3-way match holds the bill for the Finance Manager.
