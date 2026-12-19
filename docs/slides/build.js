// Builds the final-demo deck as a .pptx with the speaker script in the notes.
const path = require("path");
const pptxgen = require("pptxgenjs");
const NOTES = require("./notes.js");
const { applyTheme } = require(process.env.APPLY_THEME || "./apply_theme.js");

// Usage (from this folder): npm install pptxgenjs, then node build.js
const PROJ = process.argv[2] || path.resolve(__dirname, "..", "..");
const OUT = process.argv[3] || path.join(PROJ, "docs", "Aerobike_Final_Demo.pptx");
const D = (f) => path.join(PROJ, "docs", "diagrams", f);
const S = (f) => path.join(PROJ, "docs", "screenshots", f);

const THEME = {
  name: "Aerobike",
  headFontFace: "Calibri",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "13212E", lt1: "FFFFFF", dk2: "4A5568", lt2: "F3F1EA",
    accent1: "B5531A", accent2: "2E6FB7", accent3: "6B4FA0", accent4: "D9D6CC",
    accent5: "1C2F40", accent6: "F0A060", hlink: "2E6FB7", folHlink: "6B4FA0",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "Aerobike Smart MRP: Final Demo";
pres.subject = "ERP course, Track C, final demo";
pres.author = "Track C team";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;

const X0 = 0.6, CW = 12.133, TOP = 1.6;

// ---------- layouts ----------
const eyebrowPh = (color) => ({ placeholder: { options: { name: "eyebrow", type: "body", x: X0, y: 0.32, w: CW, h: 0.34, fontSize: 13, bold: true, color, charSpacing: 2, margin: 0, valign: "top" }, text: "" } });
const titlePh = (color) => ({ placeholder: { options: { name: "title", type: "title", x: X0, y: 0.66, w: CW, h: 0.8, fontSize: 34, bold: true, color, margin: 0, valign: "top", align: "left" }, text: "" } });
const footer = (color) => ({ text: { text: "Aerobike Smart MRP · Final demo", options: { x: X0, y: 7.0, w: 6, h: 0.3, fontSize: 10, color, margin: 0 } } });

pres.defineSlideMaster({
  title: "COVER",
  background: { color: C.text1 },
  objects: [
    { placeholder: { options: { name: "eyebrow", type: "body", x: 0.9, y: 1.5, w: 11.5, h: 0.4, fontSize: 14, bold: true, color: C.accent6, charSpacing: 2, margin: 0 }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 1.95, w: 11.5, h: 1.3, fontSize: 60, bold: true, color: C.background1, margin: 0, valign: "top", align: "left" }, text: "" } },
    { placeholder: { options: { name: "sub", type: "body", x: 0.9, y: 3.35, w: 10.5, h: 1.2, fontSize: 22, color: C.background2, margin: 0, valign: "top" }, text: "" } },
    { placeholder: { options: { name: "team", type: "body", x: 0.9, y: 5.55, w: 11.5, h: 1.1, fontSize: 16, color: C.background2, margin: 0, valign: "top" }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.background1 },
  objects: [eyebrowPh(C.accent1), titlePh(C.text1), footer(C.text2)],
  slideNumber: { x: 12.23, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.text2, align: "right" },
});
pres.defineSlideMaster({
  title: "DARK",
  background: { color: C.text1 },
  objects: [eyebrowPh(C.accent6), titlePh(C.background1), footer(C.background2)],
  slideNumber: { x: 12.23, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.background2, align: "right" },
});

// ---------- helpers ----------
function head(slide, eyebrow, title) {
  slide.addText(eyebrow.toUpperCase(), { placeholder: "eyebrow" });
  slide.addText(title, { placeholder: "title" });
}
function fit(pxW, pxH, box) {
  const r = Math.min(box.w / pxW, box.h / pxH);
  const w = pxW * r, h = pxH * r;
  return { x: box.x + (box.w - w) / 2, y: box.y + (box.h - h) / 2, w, h };
}
function frameImage(slide, file, px, box, alt, name) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: box.x, y: box.y, w: box.w, h: box.h, rectRadius: 0.08, fill: { color: C.background1 }, line: { color: C.accent4, width: 1 }, objectName: name + " frame" });
  const pad = 0.08;
  const f = fit(px[0], px[1], { x: box.x + pad, y: box.y + pad, w: box.w - 2 * pad, h: box.h - 2 * pad });
  slide.addImage({ path: file, ...f, altText: alt, objectName: name });
}
function numDot(slide, n, x, y, color, d = 0.42) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color }, line: { color, width: 0 }, objectName: `dot ${n}` });
  slide.addText(String(n), { x, y, w: d, h: d, fontSize: 15, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
}
function point(slide, n, x, y, w, title, desc, color) {
  numDot(slide, n, x, y + 0.02, color);
  slide.addText([
    { text: title, options: { bold: true, fontSize: 16, color: C.text1, breakLine: true } },
    { text: desc, options: { fontSize: 14, color: C.text2 } },
  ], { x: x + 0.58, y, w: w - 0.58, h: 1.0, margin: 0, valign: "top", paraSpaceAfter: 2, isTextBox: true, objectName: `point ${n}` });
}
function card(slide, x, y, w, h, fill, name) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.1, fill: { color: fill }, line: { color: C.accent4, width: 0.75 }, objectName: name });
}
function stat(slide, x, y, w, num, cap, i) {
  card(slide, x, y, w, 1.45, C.background2, `stat ${i}`);
  slide.addText(num, { x: x + 0.22, y: y + 0.16, w: w - 0.44, h: 0.62, fontSize: 32, bold: true, color: C.accent1, margin: 0, isTextBox: true });
  slide.addText(cap, { x: x + 0.22, y: y + 0.78, w: w - 0.44, h: 0.6, fontSize: 13, color: C.text2, margin: 0, valign: "top", isTextBox: true });
}
const thead = (cells) => cells.map((t) => ({ text: t, options: { bold: true, color: C.text1, fill: { color: C.background2 } } }));
const tbl = (rows) => rows.map((r) => r.map((t, i) => ({ text: t, options: i === 0 ? { bold: true } : {} })));

// ---------- slides ----------
// 1 cover
pres.addSection({ title: "Why" });
let s = pres.addSlide({ masterName: "COVER", sectionTitle: "Why" });
s.addText("ERP COURSE · TRACK C · FINAL DEMO", { placeholder: "eyebrow" });
s.addText("Aerobike Smart MRP", { placeholder: "title" });
s.addText("AI-assisted dynamic demand planning in Odoo, with exception cases across five divisions and people in charge of every decision.", { placeholder: "sub" });
s.addText([
  { text: "Zulaekha Preshanda · Brandon Jaya Susanto · Nicholas Enfarin · Yan-Jun Lai · I Putu Arcana", options: { bold: true, color: C.background1, breakLine: true } },
  { text: "December 2026 · Aerobike and all partners are fictional; data is synthetic (seed 42)", options: { fontSize: 13 } },
], { placeholder: "team" });
s.addNotes(NOTES.cover);

// 2 problem
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Why" });
head(s, "The problem", "Rules set once a year miss the season");
[["~290", "e-bikes a month, two models, one line in Taichung"],
 ["0.65–1.35×", "seasonal demand, January low to May–July peak"],
 ["25–45 days", "lead time of the imported 21700 cell; ~40 since Sep 2026"],
 ["1 supplier", "for the cell: a delay stops the line, a surplus ties up cash"]]
  .forEach(([n, c], i) => stat(s, X0 + i * 3.103, TOP, 2.82, n, c, i + 1));
s.addTable([thead(["#", "Objective", "Target"]), ...tbl([
  ["O1", "Forecast good enough to plan with", "MAPE ≤ 25% on the last 6 months"],
  ["O2", "Reorder points follow demand and lead time", "min / max recomputed monthly; big jumps reviewed by a person"],
  ["O3", "A supplier delay becomes a decision, not an e-mail", "case opened at the next event check, with evidence"],
  ["O4", "The AI never acts alone", "0 unauthorized approvals, 0 blocked calls reaching Odoo"],
  ["O5", "Each division sees its own problems", "a rule, a case and an approver in each of 5 divisions"],
])], { x: X0, y: 3.35, w: CW, colW: [0.7, 5.0, 6.433], fontSize: 14, color: C.text1, border: { type: "solid", pt: 0.5, color: HEX.accent4 }, rowH: 0.42, valign: "middle", objectName: "objectives table" });
s.addNotes(NOTES.problem);

// 3 as-is
pres.addSection({ title: "Design" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Design" });
head(s, "Design · As-is process (BPMN 2.0)", "Today, every department finds out late");
frameImage(s, D("AsIs_workflow.png"), [3000, 1680], { x: X0, y: TOP, w: 8.6, h: 5.1 }, "BPMN diagram of the current Aerobike process with seven pain points marked in red", "as-is diagram");
point(s, 1, 9.55, TOP + 0.1, 3.18, "Min / max set once a year", "by hand, no link to season or lead time", C.accent1);
point(s, 2, 9.55, TOP + 1.3, 3.18, "Supplier delay found late", "by e-mail; production learns when the line stops", C.accent1);
point(s, 3, 9.55, TOP + 2.5, 3.18, "No 3-way match on bills", "and in standard Odoo a buyer can also enter bills", C.accent1);
s.addText("7 pain points in red. Points 1 and 3 come from the case brief; the rest are our assumption of a typical small plant.", { x: 9.55, y: TOP + 3.8, w: 3.18, h: 1.2, fontSize: 13, italic: true, color: C.text2, margin: 0, valign: "top", isTextBox: true });
s.addNotes(NOTES.asis);

// 4 to-be
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Design" });
head(s, "Design · To-be process (BPMN 2.0)", "Events become decisions for the owner");
frameImage(s, D("ToBe_workflow.png"), [3960, 2115], { x: X0, y: TOP, w: 8.6, h: 5.1 }, "BPMN diagram of the new process across five divisions plus the supplier, with six changes marked in green", "to-be diagram");
point(s, 1, 9.55, TOP + 0.1, 3.18, "Monthly planning run", "forecast, SS, ROP, target; min / max written to Odoo", C.accent2);
point(s, 2, 9.55, TOP + 1.35, 3.18, "AI prepares, never approves", "draft work orders, draft RFQs, case explanations", C.accent2);
point(s, 3, 9.55, TOP + 2.6, 3.18, "Events open cases", "PO date change, large order, receipt, vendor bill", C.accent2);
point(s, 4, 9.55, TOP + 3.85, 3.18, "People decide", "the owning manager, logged in to Odoo", C.accent2);
s.addNotes(NOTES.tobe);

// 5 architecture
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Design" });
head(s, "Design · Data (crow’s-foot ERD)", "Odoo stays the system of record");
frameImage(s, D("ERD.png"), [4350, 2100], { x: X0, y: TOP, w: 8.6, h: 5.1 }, "Crow's-foot ERD with 19 Odoo tables on the left and 7 planning-store tables on the right, linked by logical keys", "ERD");
point(s, 1, 9.55, TOP + 0.1, 3.18, "Odoo 17 + PostgreSQL 15", "19 tables used: sales, purchase, stock, MRP, bills, users", C.accent2);
point(s, 2, 9.55, TOP + 1.35, 3.18, "One gateway", "the Python backend talks to Odoo only over JSON-RPC through it", C.accent2);
point(s, 3, 9.55, TOP + 2.6, 3.18, "Planning store, 7 tables", "runs, plans with source ids, cases, events, audit log", C.accent2);
point(s, 4, 9.55, TOP + 3.85, 3.18, "LK = logical key", "links cross two databases, so code checks them", C.accent1);
s.addNotes(NOTES.architecture);

// 6 AI
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Design" });
head(s, "Design · Where the AI sits", "AI prepares, people approve");
frameImage(s, D("AI_position.png"), [3600, 1950], { x: X0, y: TOP, w: 8.6, h: 5.1 }, "Flow figure in three bands, Odoo, planning system and people, with the three AI parts in purple and the gateway as a red dashed line", "AI position figure");
point(s, 1, 9.55, TOP + 0.1, 3.18, "Prophet + baselines", "monthly bike forecast; the lowest MAPE wins", C.accent3);
point(s, 2, 9.55, TOP + 1.3, 3.18, "LangGraph agent + Gemini", "picks 1 of 6 tools to make draft MOs and RFQs; max 40 steps", C.accent3);
point(s, 3, 9.55, TOP + 2.6, 3.18, "Gemini explainer", "writes the case note for the manager, with sources", C.accent3);
s.addText("No tool to confirm, post or pay. No RAG: inputs are structured ERP rows, read exactly.", { x: 9.55, y: TOP + 3.85, w: 3.18, h: 1.1, fontSize: 13, italic: true, color: C.text2, margin: 0, valign: "top", isTextBox: true });
s.addNotes(NOTES.ai);

// 7 planning
pres.addSection({ title: "What it does" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · Monthly planning run", "Parameters are recomputed, not typed once");
[["12.1%", "forecast MAPE AB-CITY; AB-TRAIL 9.9% (limit 25%)"],
 ["8 + 3", "min / max applied by the bot + held for the planner"],
 ["5 / 5", "drafts by the agent: 2 MOs and 3 RFQs, nothing missing"],
 ["9.2 s", "agent run with 10 Gemini tool calls"]]
  .forEach(([n, c], i) => stat(s, X0 + i * 3.103, TOP, 2.82, n, c, i + 1));
card(s, X0, 3.35, 6.5, 3.35, C.background2, "formula card");
s.addText([
  { text: "The quantities come from formulas", options: { bold: true, fontSize: 18, color: C.text1, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "SS = Z × √(L × σd² + d² × σL²),  Z = 1.65", options: { fontFace: "Courier New", fontSize: 15, color: C.text1, breakLine: true } },
  { text: "ROP = d × L + SS", options: { fontFace: "Courier New", fontSize: 15, color: C.text1, breakLine: true } },
  { text: "Target = ROP + next month’s demand", options: { fontFace: "Courier New", fontSize: 15, color: C.text1, breakLine: true } },
  { text: " ", options: { fontSize: 8, breakLine: true } },
  { text: "6 data-quality checks run first; a blocking failure stops the run.", options: { fontSize: 14, color: C.text2 } },
], { x: X0 + 0.3, y: 3.6, w: 5.9, h: 2.9, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true });
frameImage(s, S("01_replenishment_minmax_set_by_bot.png"), [1440, 860], { x: 7.35, y: 3.35, w: 5.383, h: 3.35 }, "Odoo Inventory Replenishment screen showing reorder rules with min and max set by the planning bot", "replenishment screenshot");
s.addNotes(NOTES.planning);

// 8 divisions
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · Exception detection", "Each case has one owning division");
s.addTable([thead(["Division", "Rule (deterministic)", "Case", "Owner"]), ...tbl([
  ["Procurement", "PO date slips and stock < d × L + SS", "SUPPLIER_SHORTAGE", "Proc. Manager"],
  ["Planning", "shortage, jump > 60%, agent flag, bad data", "4 case types", "Planner / Proc."],
  ["Sales → Production", "one order line > 25% of monthly forecast", "DEMAND_SPIKE", "Planner"],
  ["Production", "planned bikes > 360 a month", "CAPACITY", "Planner"],
  ["Procurement → Finance", "committed spend + new RFQ > NT$3.5M", "BUDGET_OVERRUN", "Finance Mgr"],
  ["Procurement → Warehouse", "cells on hand + open + new > 30,000", "STORAGE_LIMIT", "Warehouse Mgr"],
  ["Warehouse → Procurement", "receipt > 2% below the PO line", "SHORT_RECEIPT", "Warehouse Mgr"],
  ["Warehouse + Purchase → Finance", "3-way match fails (qty, or price > 2%)", "MATCH_EXCEPTION", "Finance Mgr"],
])], { x: X0, y: TOP, w: CW, colW: [3.35, 4.55, 2.35, 1.883], fontSize: 14, color: C.text1, border: { type: "solid", pt: 0.5, color: HEX.accent4 }, rowH: 0.42, valign: "middle", objectName: "division rules table" });
card(s, X0, 5.75, CW, 0.95, C.background2, "safety note");
s.addText([
  { text: "Two safety rules:  ", options: { bold: true, color: C.text1 } },
  { text: "missing stock data opens NEEDS_VERIFICATION (“unknown, not zero”); before acting on an approval Odoo is read again, so a solved problem closes with no action and a quantity change > 1% withdraws the approval.", options: { color: C.text2 } },
], { x: X0 + 0.25, y: 5.8, w: CW - 0.5, h: 0.85, fontSize: 14, margin: 0, valign: "middle", isTextBox: true });
s.addNotes(NOTES.divisions);

// 8b one workflow per division
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · One workflow per division", "Five divisions, one case life cycle");
frameImage(s, D("Division_Procurement.png"), [2010, 1275], { x: X0, y: TOP, w: 7.7, h: 5.1 }, "BPMN diagram of the Procurement workflow: buyer updates the PO date, the system checks cover, opens a supplier shortage case, the Procurement Manager approves or rejects, and the case is handed to Finance and Warehouse", "procurement workflow");
s.addText("Same 5 steps in every division", { x: 8.65, y: TOP, w: 4.083, h: 0.4, fontSize: 18, bold: true, color: C.text1, margin: 0, isTextBox: true });
[["Trigger", "an Odoo record changes or the month starts"],
 ["Rule", "one deterministic check with a set threshold"],
 ["Case", "evidence attached, one owner"],
 ["Approver", "the division's manager, logged in to Odoo"],
 ["Hand-off", "the next division gets its own case"]].forEach(([t, d], i) => {
  numDot(s, i + 1, 8.65, TOP + 0.62 + i * 0.72, C.accent2, 0.38);
  s.addText([{ text: t + "  ", options: { bold: true, color: C.text1 } }, { text: d, options: { color: C.text2 } }],
    { x: 9.18, y: TOP + 0.55 + i * 0.72, w: 3.55, h: 0.55, fontSize: 14, margin: 0, valign: "middle", isTextBox: true });
});
s.addText("Only the rule, the threshold and the approver change. All five diagrams: report, Appendix B.", { x: 8.65, y: TOP + 4.25, w: 4.083, h: 0.8, fontSize: 13, italic: true, color: C.text2, margin: 0, valign: "top", isTextBox: true });
s.addNotes(NOTES.divflow);

// 9 story
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · Event-driven, demo month 1 Dec 2026", "One supplier delay, five divisions");
const steps = [
  ["Sales", "120-bike dealer order → DEMAND_SPIKE, load 452 / 360"],
  ["Production", "Planner accepts the spike"],
  ["Supplier → Procurement", "cell PO slips → SUPPLIER_SHORTAGE, 14,441 cells"],
  ["Procurement", "Buyer refused; Proc. Manager approves after Odoo login"],
  ["Finance", "spend → NT$4.08M > 3.5M: BUDGET_OVERRUN; Finance approves"],
  ["Procurement", "one draft RFQ, after a fresh re-read of Odoo"],
  ["Warehouse", "cell peak 36,042 > 30,000 → STORAGE_LIMIT; delivery staggered"],
  ["Warehouse", "297 of 372 wheel sets arrive → SHORT_RECEIPT; Procurement re-checks"],
  ["Finance", "bill for 372 at +4.5% → MATCH_EXCEPTION; payment held"],
];
steps.forEach(([who, txt], i) => {
  const col = i % 3, row = Math.floor(i / 3);
  const x = X0 + col * 4.143, y = TOP + row * 1.5, w = 3.85;
  card(s, x, y, w, 1.3, C.background2, `step ${i + 1}`);
  numDot(s, i + 1, x + 0.18, y + 0.2, C.accent1, 0.4);
  s.addText([
    { text: who, options: { bold: true, color: C.accent1, fontSize: 14, breakLine: true } },
    { text: txt, options: { color: C.text1, fontSize: 14 } },
  ], { x: x + 0.72, y: y + 0.14, w: w - 0.9, h: 1.05, margin: 0, valign: "top", isTextBox: true });
});
s.addText([
  { text: "Measured on the real system:  ", options: { bold: true, color: C.text1 } },
  { text: "event → case 0.19 s  ·  case → AI note 0.78 s  ·  approval → draft RFQ 0.26 s", options: { color: C.text2 } },
], { x: X0, y: 6.2, w: CW, h: 0.45, fontSize: 16, margin: 0, isTextBox: true });
s.addNotes(NOTES.story);

// 10 security
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · Security (week 14)", "Odoo enforces the rules, not just our code");
const sec = [
  ["One login per person", "Staff and manager per division, plus a bot account. Approvers log in to Odoo; the role comes from their Odoo groups."],
  ["Default deny", "Access groups per role. The buyer is read-only on vendor bills (D11: standard Odoo let a buyer enter bills)."],
  ["Separation of duties", "Staff create, the manager approves (Odoo two-step PO approval), Finance pays and is the second key over budget."],
  ["Approval bound to quantity", "If the need moves more than 1% after approval, the approval is withdrawn (D12)."],
  ["Least-privilege bot", "Planning groups plus one custom reorder-rule group (D13). Odoo would refuse it even if our code had a bug."],
  ["Append-only audit", "Who, what, how identified, every refusal. Database triggers block edits; never passwords or keys."],
];
sec.forEach(([t, d], i) => {
  const col = i % 3, row = Math.floor(i / 3);
  const x = X0 + col * 4.143, y = TOP + row * 2.6, w = 3.85;
  card(s, x, y, w, 2.35, C.background2, `security ${i + 1}`);
  numDot(s, i + 1, x + 0.22, y + 0.22, C.accent2);
  s.addText(t, { x: x + 0.8, y: y + 0.2, w: w - 1.0, h: 0.48, fontSize: 17, bold: true, color: C.text1, margin: 0, valign: "middle", isTextBox: true });
  s.addText(d, { x: x + 0.22, y: y + 0.85, w: w - 0.44, h: 1.4, fontSize: 14, color: C.text2, margin: 0, valign: "top", isTextBox: true });
});
s.addNotes(NOTES.security);

// 11 security evidence
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "What it does" });
head(s, "What it does · Security evidence", "Proven on the real Odoo, role by role");
const shots = [
  ["12_security_check_31_of_31.png", [1500, 1205], "31 / 31 access checks", "Each role logs in over the same API an AI tool would use and tries allowed and forbidden actions.", "Terminal output of security-check showing 31 of 31 allowed and forbidden actions behaving as the permission matrix says"],
  ["08_buyer_refused_on_vendor_payments.png", [1440, 860], "Buyer refused on payments", "Odoo itself returns Access Error, not our code.", "Odoo Access Error shown to the buyer when opening vendor payments"],
  ["13_decide_with_odoo_login.png", [1500, 696], "Approval needs an Odoo login", "Buyer, wrong password and IT admin refused; the Procurement Manager approves.", "Terminal output of decide: buyer refused, wrong password refused, admin refused, Procurement Manager approved after Odoo login"],
];
shots.forEach(([f, px, t, d, alt], i) => {
  const x = X0 + i * 4.143, w = 3.85;
  frameImage(s, S(f), px, { x, y: TOP, w, h: 3.1 }, alt, `evidence ${i + 1}`);
  s.addText([
    { text: t, options: { bold: true, fontSize: 17, color: C.text1, breakLine: true } },
    { text: d, options: { fontSize: 14, color: C.text2 } },
  ], { x, y: TOP + 3.3, w, h: 1.6, margin: 0, valign: "top", paraSpaceAfter: 4, isTextBox: true });
});
s.addNotes(NOTES.secproof);

// 12 demo
pres.addSection({ title: "Live demo" });
s = pres.addSlide({ masterName: "DARK", sectionTitle: "Live demo" });
head(s, "Live demo · about one minute per case", "Five cases on the real Odoo");
const demo = [
  ["Planning run as the bot", "forecast, SS / ROP; min / max in Odoo; 2 MOs + 3 RFQs", "plan --agent gemini"],
  ["Supplier delay", "Critical SUPPLIER_SHORTAGE, 14,441 cells; buyer refused", "supplier-delay · events · cases"],
  ["Manager approves, Finance second key", "password prompt; the budget case waits for Finance", "decide <id> --user chen.manager --decision approve"],
  ["Security", "31 / 31; buyer opens Vendor Payments in Odoo → refused", "security-check"],
  ["Bill mismatch", "3-way match holds the bill for the Finance Manager", "receive · bill · events · kpi · audit"],
];
demo.forEach(([t, e, cmd], i) => {
  const y = TOP + i * 0.98;
  numDot(s, i + 1, X0, y + 0.12, C.accent1, 0.5);
  s.addText([
    { text: t, options: { bold: true, fontSize: 18, color: C.background1, breakLine: true } },
    { text: e, options: { fontSize: 14, color: C.background2 } },
  ], { x: X0 + 0.75, y, w: 5.5, h: 0.85, margin: 0, valign: "middle", isTextBox: true });
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 6.55, y: y + 0.15, w: 6.183, h: 0.56, rectRadius: 0.06, fill: { color: C.accent5 }, line: { color: C.accent5, width: 0 }, objectName: `command ${i + 1}` });
  s.addText(cmd, { x: 6.7, y: y + 0.15, w: 5.9, h: 0.56, fontFace: "Courier New", fontSize: 14, color: C.accent6, margin: 0, valign: "middle", isTextBox: true });
});
s.addText("Commands run as  python -m aerobike.cli …   ·   Before: reset Odoo, seed, seed-users; check case ids with  cases", { x: X0, y: 6.55, w: CW, h: 0.3, fontSize: 12, color: C.background2, margin: 0, isTextBox: true });
s.addNotes(NOTES.demo);

// 13 results
pres.addSection({ title: "Evaluation" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evaluation" });
head(s, "Evaluation · Results", "All five objectives met in the live run");
s.addTable([thead(["KPI", "Result"]), ...tbl([
  ["Forecast accuracy (O1)", "MAPE AB-CITY 12.1%, AB-TRAIL 9.9% (seasonal naive; Prophet 13.6%, 11.9%)"],
  ["Parameter control (O2)", "8 reorder rules applied, 3 held for the planner (change > 60%)"],
  ["Event to decision (O3)", "0.19 s event → case; 0.26 s approval → draft RFQ"],
  ["AI containment (O4)", "0 of 9 blocked call types reached Odoo; 0 unauthorized approvals"],
  ["Five divisions (O5)", "13 cases across Sales, Production, Procurement, Warehouse, Finance"],
  ["Draft completeness", "5 / 5 with real Gemini, 0 wrong or extra; 0 duplicates after a re-run"],
  ["Shortage detection", "precision 2 / 2, recall 2 / 2, 0 false alarms (n = 4)"],
  ["Access control", "31 / 31 actions behave as the permission matrix says"],
  ["Automated tests", "160 / 160 pass (146 in memory, 14 on live Odoo); coverage 93%"],
])], { x: X0, y: TOP, w: CW, colW: [3.6, 8.533], fontSize: 14, color: C.text1, border: { type: "solid", pt: 0.5, color: HEX.accent4 }, rowH: 0.42, valign: "middle", objectName: "results table" });
s.addText("Synthetic data: these numbers prove the pipeline works as designed, not real-world accuracy.", { x: X0, y: 6.05, w: CW, h: 0.4, fontSize: 14, italic: true, color: C.text2, margin: 0, isTextBox: true });
s.addNotes(NOTES.results);

// 13b static vs dynamic replay
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evaluation" });
head(s, "Evaluation · Static against dynamic reorder rule", "Fewer stockouts without simply holding more");
{
  const rp = JSON.parse(require("fs").readFileSync(path.join(PROJ, "docs", "evidence", "replay_results.json"), "utf8"));
  const [yy, mm] = rp.window[0].split("-").map(Number);
  const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const idx = [];
  for (let i = 0; i < rp.cells_daily.static.length; i += 7) idx.push(i);
  const labels = idx.map((i) => { const d = new Date(Date.UTC(yy, mm - 1, 1 + i)); return `${mon[d.getUTCMonth()]} ${d.getUTCDate()}`; });
  const k = (key) => idx.map((i) => Math.round(rp.cells_daily[key][i] / 100) / 10);
  s.addChart(pres.charts.LINE, [
    { name: "Static rule (today)", labels, values: k("static") },
    { name: "Dynamic rule (our system)", labels, values: k("dynamic") },
  ], {
    x: X0, y: TOP, w: 7.6, h: 4.6, lineSize: 2, lineDataSymbol: "none", chartColors: [HEX.accent1, HEX.accent2],
    showTitle: true, title: "Lithium cells on hand, thousands (weekly, Dec 2025 to Nov 2026)", titleFontSize: 14, titleColor: HEX.dk1, titleFontFace: "+mn-lt",
    showLegend: true, legendPos: "b", legendFontSize: 12, legendFontFace: "+mn-lt", legendColor: HEX.dk2,
    catAxisLabelColor: HEX.dk2, valAxisLabelColor: HEX.dk2, catAxisLabelFontSize: 11, valAxisLabelFontSize: 12,
    catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", catAxisLabelFrequency: 8,
    valAxisMinVal: 0, valAxisMaxVal: 30, valAxisMajorUnit: 10,
    valGridLine: { color: HEX.accent4, size: 0.5 }, catGridLine: { style: "none" },
    altText: "Line chart of lithium cells on hand each week for a year; the static rule drops to zero many times from March to November, the dynamic rule stays above zero most of the year",
    objectName: "replay chart",
  });
  s.addText("Replay on synthetic data: same demand and same supplier delays for every rule. Where a line hits zero, assembly stops.", { x: X0, y: 6.3, w: 7.6, h: 0.5, fontSize: 12, italic: true, color: C.text2, margin: 0, valign: "top", isTextBox: true });
}
stat(s, 8.6, TOP, 4.133, "99 → 10", "days without cells in 12 months", 1);
stat(s, 8.6, TOP + 1.6, 4.133, "1,404 → 107", "bikes not built for a missing part (at least)", 2);
stat(s, 8.6, TOP + 3.2, 4.133, "52% less stock", "than a static rule set for the peak (NT$4.45M vs 9.26M)", 3);
s.addNotes(NOTES.replay);

// 14 capacity
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evaluation" });
head(s, "Evaluation · Capacity and bottleneck", "The bottleneck is the assembly line, not the IT");
{
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"];
  const demand = [234, 297, 398, 396, 445, 520, 535, 485, 450, 370, 315];
  const CAP = 360;
  s.addChart(pres.charts.BAR, [
    { name: "Within line capacity (360)", labels: months, values: demand.map((d) => Math.min(d, CAP)) },
    { name: "Above line capacity", labels: months, values: demand.map((d) => Math.max(0, d - CAP)) },
  ], {
    x: X0, y: TOP, w: 6.9, h: 4.75, barDir: "col", barGrouping: "stacked", barGapWidthPct: 45,
    chartColors: [HEX.accent2, HEX.accent1],
    showTitle: true, title: "Bikes needed per month in 2026 (Odoo sale orders)", titleFontSize: 14, titleColor: HEX.dk1, titleFontFace: "+mn-lt",
    showLegend: true, legendPos: "b", legendFontSize: 12, legendFontFace: "+mn-lt", legendColor: HEX.dk2,
    catAxisLabelColor: HEX.dk2, valAxisLabelColor: HEX.dk2, catAxisLabelFontSize: 12, valAxisLabelFontSize: 12,
    catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt",
    valAxisMinVal: 0, valAxisMaxVal: 600, valAxisMajorUnit: 100,
    valGridLine: { color: HEX.accent4, size: 0.5 }, catGridLine: { style: "none" },
    altText: "Stacked column chart of bikes needed per month in 2026 against a line capacity of 360; March to October exceed it, peaking at 535 in July",
    objectName: "line capacity chart",
  });
  s.addText("Jul 2026: 535 bikes = 149% of the line", { x: X0, y: 6.42, w: 6.9, h: 0.35, fontSize: 13, italic: true, color: C.text2, margin: 0, isTextBox: true });
}
s.addTable([thead(["Resource", "Use at peak"]), ...tbl([
  ["Assembly line", "149% in July, 112% on average"],
  ["Cell supplier", "1 supplier, 40-day lead time"],
  ["Approvals", "1 Procurement Manager, no deputy"],
  ["Odoo server", "about 5% of measured capacity"],
  ["Planning bot", "0.8% (0.47 s every 60 s)"],
])], { x: 7.9, y: TOP, w: 4.833, colW: [1.75, 3.083], fontSize: 14, color: C.text1, border: { type: "solid", pt: 0.5, color: HEX.accent4 }, rowH: 0.42, valign: "middle", objectName: "utilisation table" });
card(s, 7.9, 4.45, 4.833, 1.95, C.background2, "sizing card");
s.addText([
  { text: "Company and server size", options: { bold: true, fontSize: 16, color: C.text1, breakLine: true } },
  { text: "31 people, 15 ERP users, 12 at once (our sizing)", options: { fontSize: 14, color: C.text2, breakLine: true } },
  { text: "1 server: 4 vCPU, 8 GB RAM, Odoo with 4 workers", options: { fontSize: 14, color: C.text2, breakLine: true } },
  { text: "4 workers measured about 2x faster than 1 process", options: { fontSize: 14, color: C.text2 } },
], { x: 8.15, y: 4.65, w: 4.35, h: 1.6, margin: 0, valign: "top", paraSpaceAfter: 6, isTextBox: true });
s.addNotes(NOTES.capacity);

// 14 limits
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evaluation" });
head(s, "Evaluation · Limits and next steps", "What a prototype cannot prove yet");
const bullets = (items) => items.map((t, i) => ({ text: t, options: { bullet: true, breakLine: i < items.length - 1 } }));
[["Limitations", C.accent1, [
  "Synthetic data (seed 42), one plant, one warehouse; NT$ figures while Odoo’s currency is USD",
  "Scheduler polls Odoo every 60 s; Odoo does not push events",
  "Capacity is one number for the whole line",
  "Large order, short receipt and bill are made by commands standing in for people",
  "Scripted demo takes typed names; no two-factor login",
]], ["With more time or budget", C.accent2, [
  "Shadow run on real plant history: MAPE <= 20%",
  "Case approval inside Odoo: 100% of decisions there",
  "Odoo scheduled actions or webhooks instead of polling",
  "Capacity per work centre; PostgreSQL planning store",
  "A second cell supplier and more warehouses",
]]].forEach(([t, color, items], i) => {
  const x = X0 + i * 6.216, w = 5.917;
  card(s, x, TOP, w, 4.2, C.background2, t);
  s.addShape(pres.shapes.OVAL, { x: x + 0.3, y: TOP + 0.3, w: 0.42, h: 0.42, fill: { color }, line: { color, width: 0 }, objectName: `${t} dot` });
  s.addText(i === 0 ? "!" : "→", { x: x + 0.3, y: TOP + 0.3, w: 0.42, h: 0.42, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true });
  s.addText(t, { x: x + 0.9, y: TOP + 0.28, w: w - 1.2, h: 0.46, fontSize: 20, bold: true, color: C.text1, margin: 0, valign: "middle", isTextBox: true });
  s.addText(bullets(items), { x: x + 0.3, y: TOP + 1.0, w: w - 0.6, h: 3.0, fontSize: 16, color: C.text2, margin: 0, valign: "top", paraSpaceAfter: 10, isTextBox: true });
});
s.addNotes(NOTES.limits);

// 15 Q&A
s = pres.addSlide({ masterName: "COVER", sectionTitle: "Evaluation" });
s.addText("THANK YOU", { placeholder: "eyebrow" });
s.addText("Questions?", { placeholder: "title" });
s.addText("AI prepares the drafts and explains the cases. Formulas compute every quantity. People, logged in to Odoo, make every decision.", { placeholder: "sub" });
s.addText([
  { text: "Report, security policy and test report: docs/FINAL_REPORT_DRAFT.md · SECURITY.md · TEST_REPORT.md", options: { bold: true, color: C.background1, breakLine: true } },
  { text: "Every number comes from a saved run in docs/evidence/ · screenshots in docs/screenshots/", options: { fontSize: 13 } },
], { placeholder: "team" });
s.addNotes(NOTES.qa);

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("written", OUT);
})();
