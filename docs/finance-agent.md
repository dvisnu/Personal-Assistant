# The Finance agent: plan and rules

**An agent or a skill?** An agent. A skill is only instructions: it would run inside Argus, with Argus's terminal and web access, and the
model would have to do the sums itself. An agent gets its own small set of tools, and nothing else. The tools do the sums.

## What it can't do, and what stops it

| It can't | Because |
|---|---|
| Reach a bank, card, UPI or payment app | There is no such tool. Its only toolset is `finance`, and that code never opens a network connection (a test reads the code and fails if somebody adds one) |
| Pay, send or move money | "Paid" only writes a line in your notebook |
| Keep card numbers, IBANs, PINs, CVVs or one-time codes | `money.py` refuses text that contains one, before it is saved. In a bank statement they're cut to the last 4 digits |
| Use the web, your terminal, Drive, email or other files | Not in its toolset; `specialist-guard` blocks the rest. It reads one kind of file: a CSV you put in `storage/` |
| Give investment, tax or loan advice | Its instructions say so. It works with your own numbers only |

What you tell it goes to the AI model you picked, as with every agent. That is also true for the assistant on the Finance page (see below).

## What it does

1. **Write down spending and income** in your own words: "200 on lunch, 60 auto". It picks the category and learns from your corrections.
2. **Budgets** per category and for the whole month, with a warning at 80% and when you go over.
3. **Budget maker**: suggests a budget from what you really spend, your bills and your savings goals. It only suggests until you say yes.
4. **Bills and subscriptions**: what's due, what's late, what they cost a year. It spots payments that repeat and aren't on the list.
   A bill and its payment belong together, in whatever order you write them down (see "Bills and payments").
5. **Safe to spend**: what's left per day, after the bills still to come and the money you set aside.
6. **Can I afford it?** Answered from your numbers; if not now, from which month.
7. **Savings goals**: how much a month to be on time, or when you get there with what you put aside.
   When you buy it, press "I bought it": the price comes out of the goal, not out of this month.
   **Left-over money**: what a month didn't use collects under Savings. Put it into a goal, use some of it this month, or correct the amount.
   It isn't added to the next month by itself.
8. **Split costs**: who owes whom. Only your own share counts as your spending.
9. **Reports**: this month against last month, trends, biggest expenses, where the month will end at this pace.
10. **Bank statements**: reads a CSV you downloaded yourself. It shows what it found first, skips what you had already written down, and
    leaves moves between your own accounts out of your spending.
11. **Export** a month as a spreadsheet file (CSV) and a readable report, in `storage/finance/`.
12. **Undo** for every change.

Together with the others: bills into your calendar (calendar), a receipt from an email (email), a report to Drive (drive).

## The Finance page

Each tab answers a question: **Overview** (what can I still spend, and will it last?), **Plan** (does every rupee have a job?), **Savings**
(where is it, and when do I get there?), **Activity** (what was that?), **Look back** (what changed?).

The bar on the Overview always adds up: what comes in = spent + bills to come + put aside + left to spend + no job yet.

The **assistant** beside it uses the model you picked for Finance:

| It does | The limit |
|---|---|
| Writes down what you type or paste | At once, with Undo, but only amounts that are in your own message. Anything else becomes a button |
| Notices things ("Worth knowing") | The findings are worked out by `insights.py`. The AI picks the useful ones and words them |
| Answers questions | Every amount it writes must be in your notebook's data. If not, it's asked once more, then that sentence is left out |
| Changes your plan, bills, goals and debts when you ask | At once, with Undo. Deleting is always a button. So is an amount you didn't write, and a bill or goal you weren't talking about |
| Suggests changes you didn't ask for | As a button. The notebook writes the words on it, not the AI, so it always says what it really does |
| Says "done" | Only if something was done. If nothing changed, it's asked again |
| Suggests a plan, sorts names in a statement | A plan that comes to more than your income is thrown away, and you see the notebook's own. For sorting it gets names, no amounts |

- **It looks by itself at most once a day**, only when you open the page and something changed since last time. That is one request to your
  model.
- **The chat stays** when you leave the page or restart Argus. You can stop an answer, try again, change what you wrote, copy, make the chat wider,
  and clear it. Clearing the chat never touches your entries.
- **What is sent:** this month's entries, totals per category for six months, bills, goals, and who owes whom. For the daily look: only the
  totals, the findings and names nobody could sort. Card numbers, PINs and codes are refused before anything is sent.
- Without AI, or if no model answers, the page shows the same numbers with the notebook's own words.

## Bills and payments

- **Payment first, bill later:** adding the bill finds the payment you already wrote down, counts it as paid, and moves on to the next date.
- **Bill first, payment later:** "rent 5000" pays the bill that is due. If the name differs ("BESCOM" for Electricity), the page asks.
- **A different amount** still pays the bill. The page then offers to change the bill's amount.
- **Missed months:** a bill that wasn't paid for a while shows once, with "I paid them" and "I didn't". It isn't counted again for every month.
- **Undo or delete a payment**, and the bill is due again.
- Notebooks from before 24 December 2026, where a bill was counted twice, are repaired when they open.

## Decisions

- **Money is counted in whole paise or cents.** Computers can't store 0.1 exactly, so sums of decimals drift.
- **The tools do the sums, not the model.** Language models make mistakes in arithmetic. The agent repeats numbers a tool gave it.
- **Where:** `storage/.finance/finance.db` (SQLite). Hidden, so the File agent, search and the Drive backup leave it alone, and git ignores
  it. To back it up, copy that folder, or export.
- **When it asks:** before deleting, before taking over a statement, and before changing more than 5 entries at once. Writing something
  down doesn't ask: that would be a question for every coffee. Undo is there instead.
- **One currency** (from your Windows settings; change it at the top of the page). For something paid in another one, give the rate; it never guesses.
- **The month** starts on the 1st.

## Parts

| File | Job |
|---|---|
| `plugins/finance/money.py` | Amounts, dates, and what may never be saved |
| `plugins/finance/book.py` | The notebook: SQLite, every change, undo |
| `plugins/finance/reports.py` | Overview, trends, budget maker, "can I afford it?" |
| `plugins/finance/insights.py` | What is worth knowing, found by plain rules, and the better plan |
| `plugins/finance/statement.py` | Reads a bank's CSV |
| `plugins/finance/export.py` | Writes the CSV and the report |
| `plugins/finance/__init__.py` | The 16 tools, and the question before deleting or importing |
| `agents/finance/` | Its instructions and settings |
| `web/backend/finance_ai.py` | The assistant on the page: what the model gets, and what it may cause |
| `web/backend/finance.py`, `web/src/pages/FinancePage.tsx`, `web/src/pages/finance/` | The Finance page. It uses the same code as the agent, so both follow the same rules |

## Tests

`tests/test_finance*.py`. The biggest one is `test_finance_months.py`: five made-up people keep the notebook for 24 months (late bills, price rises,
gifts, a lost job, split dinners, goals bought, typing mistakes and undo). A simple second calculation knows the truth, and every month the page has to say the same.

## Turning it on

Get the new files, then run `setup.cmd` again. It makes the `finance` profile and updates Argus. The app then opens on the Models page and
stays closed until the Finance agent has a model: that's the same rule as for every agent.
