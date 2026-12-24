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

What you tell it goes to the AI model you picked, as with every agent. The Finance page itself uses no AI at all.

## What it does

1. **Write down spending and income** in your own words: "200 on lunch, 60 auto". It picks the category and learns from your corrections.
2. **Budgets** per category and for the whole month, with a warning at 80% and when you go over.
3. **Budget maker**: suggests a budget from what you really spend, your bills and your savings goals. It only suggests until you say yes.
4. **Bills and subscriptions**: what's due, what's late, what they cost a year. It spots payments that repeat and aren't on the list.
5. **Safe to spend**: what's left per day, after the bills still to come and the money you set aside.
6. **Can I afford it?** Answered from your numbers; if not now, from which month.
7. **Savings goals**: how much a month to be on time.
8. **Split costs**: who owes whom. Only your own share counts as your spending.
9. **Reports**: this month against last month, trends, biggest expenses, where the month will end at this pace.
10. **Bank statements**: reads a CSV you downloaded yourself. It shows what it found first, skips what you had already written down, and
    leaves moves between your own accounts out of your spending.
11. **Export** a month as a spreadsheet file (CSV) and a readable report, in `storage/finance/`.
12. **Undo** for every change.

Together with the others: bills into your calendar (calendar), a receipt from an email (email), a report to Drive (drive).

## Decisions

- **Money is counted in whole paise or cents.** Computers can't store 0.1 exactly, so sums of decimals drift.
- **The tools do the sums, not the model.** Language models make mistakes in arithmetic. The agent repeats numbers a tool gave it.
- **Where:** `storage/.finance/finance.db` (SQLite). Hidden, so the File agent, search and the Drive backup leave it alone, and git ignores
  it. To back it up, copy that folder, or export.
- **When it asks:** before deleting, before taking over a statement, and before changing more than 5 entries at once. Writing something
  down doesn't ask: that would be a question for every coffee. Undo is there instead.
- **One currency** (from your Windows settings; change it at the top right of the month on the page). For something paid in another one, give the rate; it never guesses.
- **The month** starts on the 1st.

## Parts

| File | Job |
|---|---|
| `plugins/finance/money.py` | Amounts, dates, and what may never be saved |
| `plugins/finance/book.py` | The notebook: SQLite, every change, undo |
| `plugins/finance/reports.py` | Overview, trends, budget maker, "can I afford it?" |
| `plugins/finance/statement.py` | Reads a bank's CSV |
| `plugins/finance/export.py` | Writes the CSV and the report |
| `plugins/finance/__init__.py` | The 16 tools, and the question before deleting or importing |
| `agents/finance/` | Its instructions and settings |
| `web/backend/finance.py`, `web/src/pages/FinancePage.tsx` | The Finance page. It uses the same code as the agent, so both follow the same rules |

## Turning it on

Get the new files, then run `setup.cmd` again. It makes the `finance` profile and updates Argus. The app then opens on the Models page and
stays closed until the Finance agent has a model: that's the same rule as for every agent.
