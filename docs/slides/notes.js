// Speaker script for each slide: plain spoken English, ready to read aloud.
module.exports = {
  cover: `Good afternoon, Professor, and everyone. We are the Track C team, and our project is called Aerobike Smart MRP.

Aerobike is a fictional e-bike maker in Taichung. All the data in our demo is synthetic. We made it with a fixed random seed, so every result can be repeated.

In one sentence: our system uses AI to plan demand and materials inside Odoo, it turns business events into decisions for the right department, and it keeps people in charge of every approval.

Today we will show you the problem, our design, what the system does across five divisions, and how we made it secure. Then we will run a live demo on the real Odoo system. At the end we will share our results and our limits, and we will be happy to take your questions.`,

  problem: `First, the problem.

Aerobike builds about 290 e-bikes a month on one production line. Demand is very seasonal. In January it drops to about 65 percent of normal, and from May to July it goes up to 135 percent.

The most critical part is the 21700 lithium cell. It is imported from only one supplier in Shenzhen, and its lead time moves between 25 and 45 days. Since September it has been around 40 days.

But the reorder points in Odoo were set once a year, by hand. So in summer they are too low, and the line stops because parts are missing. In winter they are too high, and cash sits in the warehouse.

The data to react is already in the ERP, but each department looks at it separately and too late.

So we set five measurable objectives, shown in this table. O1 is forecast accuracy. O2 is reorder points that follow demand. O3 is a fast reaction to a supplier delay. O4 is that the AI never acts alone. And O5 is that every division sees its own problems. We will come back to each one on the results slide.`,

  asis: `This is the current process, drawn in BPMN 2.0. There are seven pain points, marked in red. I will highlight three of them.

First, the minimum and maximum stock levels are set once a year by hand, with no link to the season or the lead time.

Second, when the supplier delays a shipment, the buyer finds out days later by e-mail, and production only learns about it when the line stops.

Third, supplier bills are paid without a three-way match between the purchase order, the goods receipt and the bill. We also found that in standard Odoo a buyer can enter supplier bills, which breaks separation of duties.

To be honest with you: pain points one and three come directly from the case brief. The other ones are our assumption of how a typical small factory works.`,

  tobe: `This is the new process. The six changes are marked in green.

First, planning becomes a monthly run. It checks the data, makes a forecast, calculates the safety stock, the reorder point and the target stock, and writes the new minimum and maximum into Odoo.

Second, AI prepares the work. It creates draft work orders and draft requests for quotation, and it explains exceptions. But it never confirms, approves or pays anything.

Third, business events open exception cases. A supplier date change, a large sales order, a goods receipt or a supplier bill each opens a case for the department that owns it.

Fourth, people decide. Only the owning manager, logged in to Odoo with their own account, can approve a case.

The steps with a clock symbol run on their own: a scheduler service runs the monthly plan, and every sixty seconds it checks Odoo for new events. Nobody has to type a command.`,

  architecture: `Here is the data design, as a crow's foot ERD.

On the left are the 19 Odoo tables that our code reads or writes: sales, purchase, stock, manufacturing, supplier bills, and users and groups for security. Odoo 17 with PostgreSQL is the system of record.

Our Python backend runs beside Odoo in Docker. It talks to Odoo only through one gateway class, over JSON-RPC. The gateway is our trust boundary. Only reads, reorder rule values and draft orders are allowed to pass through it.

On the right are the seven tables of our own planning store: the planning runs, the item plans with the Odoo record ids they came from, the exception cases, the processed events, and an audit log. Database triggers make the audit log append-only, so nobody can edit it.

The links marked LK are logical keys. They connect two different databases, so a real foreign key is not possible. Our code checks them instead.`,

  ai: `This figure shows exactly where AI is used. There are three AI parts, shown in purple.

Number one is the forecast. Prophet competes with three simple baselines on the last six months, and the model with the lowest error wins.

Number two is the planning agent, built with LangGraph and Google Gemini. It reads the list of requirements and decides which tool to call, for example "create a draft work order" or "create a draft purchase request". It has only six tools, it can run at most 40 steps, and the tools only take a product code. The quantities always come from our formulas, never from the AI.

Number three is Gemini writing a short explanation on each shortage case for the manager, with its sources listed at the end.

The red dashed line is the gateway. The AI has no tool to confirm, post or pay.

And we do not use RAG, because our inputs are structured ERP records. We read the exact rows through the API and give only those rows to Gemini.`,

  planning: `Now, the results of the monthly planning run on the real Odoo.

The forecast error, MAPE, is 12.1 percent for the city bike and 9.9 percent for the trail bike. That is well below our 25 percent limit. One interesting point: the simple seasonal baseline beat Prophet here, and the system picked it automatically, as designed.

Next, the bot recalculated the reorder rules. It applied 8 of them directly, and it held 3 for the planner, because the change was more than 60 percent. A jump that big should be checked by a person.

The agent made 5 drafts, 2 work orders and 3 requests for quotation, with nothing missing. It took 9.2 seconds and 10 Gemini tool calls.

On the left are the formulas. Safety stock uses the variation of demand and of lead time, with a 95 percent service level. The reorder point is the demand during the lead time plus the safety stock. The target adds next month's demand.

On the right is Odoo's Replenishment screen, showing the values the bot wrote.`,

  divisions: `The lecturer asked us to integrate more than one division. So every division has its own rules, and every case has exactly one owner.

Procurement gets a supplier shortage case when a purchase order date slips and the stock will not cover demand.

A single sales order bigger than 25 percent of the monthly forecast opens a demand spike case for Production. More than 360 bikes a month is over the line capacity.

If a new purchase would push this month's spending over 3.5 million NT dollars, Finance must approve as a second key.

The cell storage room has a fire-code limit of 30,000 cells, so the Warehouse manager decides.

A receipt more than 2 percent short goes back to Procurement, and a failed three-way match holds the bill for Finance.

Two more safety rules. Missing data means "unknown", not zero. And before acting on an approval, we read Odoo again, so we never act on old numbers.`,

  story: `Here is how the cases connect in one month, as it actually ran on the real Odoo with Gemini.

One: Sales enters a 120-bike order from a dealer, and the line load becomes 452 against a capacity of 360.
Two: the planner accepts it.
Three: the cell supplier delays the shipment, and the system finds a shortage of 14,441 cells.
Four: the buyer tries to approve and is refused. The procurement manager logs in and approves.
Five: the new order would take spending to 4.08 million, over the 3.5 million budget, so Finance must also approve.
Six: only then is one draft request for quotation created, after reading Odoo again.
Seven: the cell stock would reach 36,042, over the 30,000 limit, so the warehouse splits the delivery.
Eight: only 297 of 372 wheel sets arrive.
Nine: the supplier bills all 372 at a 4.5 percent higher price, so Finance holds the payment.

As you can see at the bottom, each step took less than one second.`,

  security: `Security was the topic of week 14. Our key point is that Odoo enforces the rules, not only our code.

One: every person has their own Odoo login, and the backend has a separate bot account. When a manager approves a case, they log in with their own password, and we read their role from their Odoo groups.

Two: default deny. Each role only gets the access it needs. We found that standard Odoo lets a buyer enter supplier bills, so we made bills read-only for purchasing.

Three: separation of duties. Staff create, the manager approves with Odoo's two-step purchase approval, and Finance pays.

Four: an approval is tied to the approved quantity. If the need changes by more than 1 percent, the approval is withdrawn.

Five: the bot only has the rights that planning needs, so even a bug in our code could not make it confirm or pay.

Six: every action and every refusal goes into an audit log that cannot be edited.`,

  secproof: `And here is the evidence.

On the left: our security check logs in as each role, through the same API an AI tool would use, and tries 31 actions that should be allowed or forbidden. All 31 behave exactly as our permission matrix says.

In the middle: the buyer opens supplier payments in Odoo and gets Odoo's own Access Error. This is the server refusing, not a check inside our program.

On the right: the approval command with a real Odoo login. The buyer is refused. A wrong password is refused. The IT administrator is refused, because IT should not approve business decisions. And the procurement manager is accepted.

All of these refusals are written into the audit log.`,

  demo: `Now we will show it live on the real Odoo. We prepared five short cases.

[Switch to the terminal.]

Case one. We run "plan" with the Gemini agent. You can see the forecast, the safety stock table, and the agent's tool calls one by one. Then, in Odoo, we open Replenishment and Manufacturing to see the new values and the drafts.

Case two. We simulate a supplier delay with "supplier-delay", then run "events". A critical supplier shortage case opens. We run "cases" to see it. When the buyer tries "decide", the system refuses.

Case three. The procurement manager runs "decide", types the Odoo password, and approves. Because the order is over budget, the case now waits for Finance.

Case four. We run "security-check" and get 31 out of 31. Then in Odoo, logged in as the buyer, we open vendor payments and get the access error.

Case five. We record the short receipt and the supplier bill, and run "events" again. The three-way match holds the bill for Finance. We finish with "kpi" and "audit".

[Switch back to the slides.]`,

  divflow: `With five divisions, the work could become five separate processes, each with its own rules. That would be hard to control.

So we gave every division the same five steps. First, a trigger: a record changes in Odoo, or a new month starts. Second, one fixed rule with a clear threshold. Third, if the rule is broken, the system opens a case with the evidence attached, and the case has exactly one owner. Fourth, that division's manager logs in to Odoo and approves or rejects. Fifth, the result is handed to the next division, which gets its own case.

This example is Procurement. The buyer updates a delivery date. The system checks if stock still covers demand with the longer lead time. If not, it opens a supplier shortage case. The Procurement Manager decides, and an approved emergency order goes on to Finance for the budget and to the Warehouse for the room limit.

Only the rule, the threshold and the approver change between divisions. You can find all five diagrams in Appendix B of our report.`,

  results: `Here are our results against the five objectives.

O1: the forecast error is 12.1 and 9.9 percent, under the 25 percent limit.
O2: 8 reorder rules were applied, and 3 were held for a person.
O3: from event to case takes 0.19 seconds, and from approval to draft 0.26 seconds.
O4: none of the 9 blocked call types reached Odoo, and there were zero unauthorized approvals.
O5: one run opened 13 cases across all five divisions.

Also, the agent's drafts were complete, with no duplicates after a second run. Shortage detection found both real shortages with no false alarms, but we only had four test scenarios. All 31 access checks passed, and all 160 automated tests pass, with 93 percent code coverage.

We want to be clear: the data is synthetic. So these numbers show that the system works as designed, not how accurate it would be in a real factory.`,

  replay: `In our proposal we promised one more test: to compare the old fixed reorder rule with our dynamic rule. Here is the result.

We replayed every day of the last twelve months twice, with the same demand and the same supplier delays. The orange line is the rule Aerobike uses today. The blue line is our system, which updates the rule every month.

With the old rule, the factory had no lithium cells on ninety-nine days of the year. With our rule, only ten days. That means at least one thousand four hundred bikes could not be built before, and about one hundred now.

Of course, you could also fix the old rule by setting it very high, for the peak season. That never runs out, but it keeps about nine million NT dollars of parts in stock all year. Our rule keeps fifty-two percent less, because it goes down again after the summer.

To be fair: this is a simulation on our synthetic data. It shows the size of the effect, not a promise of real savings.`,

  capacity: `Our lecturer also asked us to show capacity, utilisation and the bottleneck. So we measured it.

First, the company. Aerobike is a small plant: we sized it at about thirty-one people, fifteen ERP users, and at most twelve people using the system at the same time.

Now look at the chart. Each bar is the number of bikes needed in one month of 2026. The blue part fits on our assembly line, which makes three hundred sixty bikes a month. The orange part is what the line cannot make. From March to October, demand was above the line every month. In July it was five hundred thirty-five bikes. That is one hundred forty-nine percent of capacity.

So the bottleneck is the assembly line, not the computer system. Our system already sees this: the Production rule opens a capacity case when planned bikes go above three hundred sixty.

The next two limits are also business limits. We have only one supplier for lithium cells, with a forty-day lead time. And only one Procurement Manager approves every shortage case.

What about the IT? We load-tested our Odoo server. In the default single-process mode it handled about thirty to forty requests per second. With four workers it handled about twice as much. Our twelve users need only about two requests per second, so the server runs at about five percent. For production we recommend one server with four CPUs and eight gigabytes of memory, running Odoo with four workers.`,
  limits: `We also want to be honest about the limits.

The data is synthetic, for one plant and one warehouse, and Odoo's currency was left at US dollars while our numbers are in NT dollars. Events are found by a scheduler that checks Odoo every sixty seconds; Odoo does not push them to us yet. Production capacity is one number for the whole line. In the demo, the large order, the short receipt and the bill are created by commands that stand in for people. And the scripted demo still takes typed user names, with no two-factor login.

In the report we give a nine-month roadmap, and every step has a target. First, a shadow run on real factory history, where the forecast error must stay under twenty percent. Then case approval inside an Odoo screen with two-factor login, so that every decision is made in Odoo, use Odoo scheduled actions or webhooks instead of polling, plan capacity per work center, move our planning store to PostgreSQL, and add a second cell supplier. That last one is a risk that software alone cannot remove.`,

  qa: `To sum up: the AI prepares the drafts and explains the cases, formulas calculate every quantity, and people, logged in to Odoo, make every decision.

The full report, the security policy and the test report are in our docs folder, and every number we showed today comes from a saved run.

Thank you for listening. We are happy to take your questions.

--- LIKELY QUESTIONS (short answers to read) ---

Q: Where is the "dynamic" planning?
A: Every month the system recalculates safety stock, reorder point and target from the latest sales, stock and lead times, and writes them into Odoo. Before, these numbers were typed in once a year.

Q: When exactly is the AI used?
A: In three places. Prophet in the forecast. The Gemini agent creating draft orders during the planning run. And Gemini writing the explanation on a shortage case. The AI never calculates quantities and never approves.

Q: Why no RAG?
A: RAG is for unstructured documents. Our data is structured ERP records, so we read the exact rows through Odoo's API and give only those rows to Gemini, with the sources listed.

Q: Why did Prophet lose to the baseline?
A: We only have 30 months of training data with a clean yearly pattern, so "same month last year" is hard to beat. The system picks the model with the lowest error, so it chose the baseline, as designed.

Q: Does the backend log in as admin?
A: Admin is only used to set up the database. For planning we run the backend as the bot account, aerobike.bot, which only has the rights planning needs. Odoo would refuse it if it tried to confirm or pay.

Q: Is this real data?
A: No. It is synthetic data from a fixed random seed, so the results are repeatable. Odoo stores and processes it exactly like real data.

Q: Why SQLite for the planning store?
A: It was simpler for the prototype, and it keeps the governance data separate from the ERP. Moving it to PostgreSQL is the production step.

Q: What if Gemini fails?
A: It happened once in a live run. The system stopped safely, created nothing, and logged the error. Now the agent retries up to three times.`,
};
