# The Planner: plan and rules

To-dos, reminders and scheduled jobs. Plan approved by the user on 25 December 2026, with two changes: a job makes an example
when you set it up (instead of asking at run time), and there is a chat beside the page. Everything must also work in the main chat.

| Step | What | State |
|---|---|---|
| 1 | Prove the risky parts | Partly: see below |
| 2 | To-dos | Built |
| 3 | Reminders: notification, email, starting with Windows | Built. Real Resend emails are not tried yet: that needs the user's key |
| 4 | The chat beside the page, and the main chat | Next |
| 5 | Jobs that report to you | |
| 6 | Jobs that act: send, change, move, trash | |
| 7 | Calendar and bills beside the to-dos, Google Tasks if a test works | |

## To-dos

- Written in plain words: "pay the hostel fees tomorrow at 6, an hour before #college". `words.py` reads them without AI. In doubt a word stays in the title.
- A repeating to-do moves to its next day when you tick it off. What you did stays in Done.
- Every change can be undone, unless the same to-do was changed again since.
- Kept in `storage/.planner/planner.db` (SQLite). Hidden, so the File agent, search and the Drive backup leave it alone, and git ignores it.

## Reminders

- The clock runs in the web server and looks every 20 seconds, also with no page open. Each reminder is claimed first, so it comes once.
- A time that was already over when you set it never rings. A repeating to-do rings every time, also if you never tick it off.
- **Notification:** Windows' own, with Snooze. If the PC was off, it comes once when it is back. Four or more at once become one.
- **Email:** from Argus through Resend. Handed over up to 7 days early (at most 40 waiting), so it arrives with the PC off. Changing or finishing a to-do cancels it.
  Without an own web domain, Resend only delivers to the address of your own account. Your note is never in the email: Resend keeps the text for 30 days.
- **No key, or Resend fails:** your own Gmail sends it, from you to you. This never asks, because it can only go to your own address.
- **Start with Windows:** one entry in the list Task Manager shows under Startup apps. start.cmd then only opens the page, and restarts Argus if its files were updated.

## Jobs: the rules for steps 5 and 6

- One yes per job covers all its runs. The yes names what the job may do: which addresses, what kind of change, where, at most how many.
- Code compares every action with that yes, inside the tool too: Hermes lets an action through if a plugin's check crashes.
- A job's specialist is traced by Hermes's `subagent_start` event (parent and child session). An action that can't be traced to its job is refused.
- When you set up a job that writes something, Argus makes an example. You say ok or not. After that it runs by itself.
- An email to somebody else that is more than 1 hour late asks first. After a timeout nothing is sent again.
- Never: commands or scripts, making or changing jobs, deleting for good, paying.

## Files

| File | What it does |
|---|---|
| `plugins/planner/words.py` | Reads plain words |
| `plugins/planner/dates.py` | Days, times, repeats |
| `plugins/planner/book.py` | The notebook: to-dos, undo, which reminders are due |
| `web/backend/reminders.py` | The clock |
| `web/backend/toast.py`, `resend.py`, `autostart.py` | Notification, email, starting with Windows |
| `web/backend/planner.py`, `web/src/pages/PlannerPage.tsx`, `web/src/pages/planner/` | The page |
| `tests/test_planner.py`, `tests/test_reminders.py` | The tests |
