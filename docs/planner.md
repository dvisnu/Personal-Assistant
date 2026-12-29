# The Planner: plan and rules

To-dos, reminders and scheduled jobs. Plan approved by the user on 25 December 2026, with two changes: a job makes an example
when you set it up (instead of asking at run time), and there is a chat beside the page. Everything must also work in the main chat.

| Step | What | State |
|---|---|---|
| 1 | Prove the risky parts | Partly: see below |
| 2 | To-dos | Built |
| 3 | Reminders: notification, email, starting with Windows | Built. Real Resend emails are not tried yet: that needs the user's key |
| 4 | The chat beside the page, and the main chat | Built |
| 5 | Jobs that report to you | Built |
| 6 | Jobs that act: send, change, move, trash | Built |
| 7 | Calendar and bills beside the to-dos | Built |
| | Google Tasks, if a test works | Open: it needs one more Google sign-in by the user |

## To-dos

- Written in plain words: "pay the hostel fees tomorrow at 6, an hour before #college". `words.py` reads them without AI. In doubt a word stays in the title.
- A repeating to-do moves to its next day when you tick it off. What you did stays in Done.
- Every change can be undone, unless the same to-do was changed again since.
- Kept in `storage/.planner/planner.db` (SQLite). Hidden, so the File agent, search and the Drive backup leave it alone, and git ignores it.
- **Also coming up:** the next 7 days of Google Calendar and the bills of the money notebook, below your to-dos. Only read. If the calendar isn't connected, only the bills show.

## Reminders

- The clock runs in the web server and looks every 20 seconds, also with no page open. Each reminder is claimed first, so it comes once.
- A time that was already over when you set it never rings. A repeating to-do rings every time, also if you never tick it off.
- **Notification:** Windows' own, with Snooze. If the PC was off, it comes once when it is back. Four or more at once become one.
- **Email:** from Argus through Resend. Handed over up to 7 days early (at most 40 waiting), so it arrives with the PC off. Changing or finishing a to-do cancels it.
  Resend can refuse that right after it took the email ("Email is not scheduled"). Argus then looks up the email's state and tries again, and never counts it as gone before Resend says so.
  If the first check can't cancel at all, nothing waits at Resend: emails go out at their time, with the PC on.
  Without an own web domain, Resend only delivers to the address of your own account. Your note is never in the email: Resend keeps the text for 30 days.
- **No key, or Resend fails:** your own Gmail sends it, from you to you. This never asks, because it can only go to your own address.
- **Start with Windows:** one entry in the list Task Manager shows under Startup apps. start.cmd then only opens the page, and restarts Argus if its files were updated.

## The chat

- The chat beside the page is a normal Argus chat: the same one is in your chat list. So both can do the same things.
- To-dos are saved at once, without asking. The page offers Undo after every answer that changed one, wherever you are.
- Argus uses the Planner itself (`planner_*`, `job_*`), without a specialist.

## Scheduled jobs

Two kinds:

| Kind | Example | At its time |
|---|---|---|
| A finished email | "At 2 pm tell Ravi I'm late" | The web server sends exactly that text. No AI, so nothing can be made up |
| A task | "Every day at 2 pm find the news and mail it to Ravi" | Argus works it out with its specialists |

**Setting one up.** For a task, Argus first does the work once without sending or changing anything. That example is on the permission card, together with
what the job may do. Without an example the tool refuses.

**One yes covers all runs.** The yes names the app, what it may do, the addresses or the folder, and how many per run. More needs a new yes (a new job, switching it back on,
another time, running it now from the chat). Less never asks (pause, delete). On the page you press the button yourself, so nothing asks.

**The guard** (`plugins/job-guard`, in every profile):

- Every run gets a pass: this run, these limits, for 20 minutes. A specialist inherits the pass of the chat that called it: Hermes says which one that was
  (`subagent_start`), and if that is missing, Hermes's list of sessions knows the parent.
- Before a tool runs, the guard compares it with the pass. Emails to somebody else, a second email, another folder: blocked, and you are told.
- A tool the guard doesn't know is blocked. If the guard itself crashes, Hermes blocks the call. If it isn't switched on in every agent, no task starts.
- Never: commands or scripts, making or changing jobs, Gmail rules, erasing for good, deleting from the money notebook.
- `argus-guard` keeps Argus's own tools away from the folder with the jobs and passes.

**Late.** Jobs run only while this PC is on.

| How late | What happens |
|---|---|
| Up to 1 hour | It runs |
| Over 1 hour, and it writes to other people | It waits for you: Do it now, or Skip it |
| Over 12 hours, happens once | It waits for you |
| Over 12 hours, repeats | Missed. The next one comes at its time |

**Limits:** one job at a time, 20 minutes per run, 20 runs a day over all jobs. Nothing is ever tried again by itself: after a timeout an email may have gone out all the same.

**The result** comes as a notification and an email to yourself. A finished email that went out only gives a notification. Every run, with what it really did, is on the page.

## Tried with the real model (25 December 2026, Claude Sonnet 4.6 and Haiku 4.5)

- A reminder, "what do I still have to do", a morning brief, a daily news job, a fixed email and an appointment: each went to the right tool.
- The news job ran for real: 35 seconds, about $0.09, one email in Gmail, no question asked.
- Not tried yet: an email through Resend, and a job at its time with the PC just switched on.

## Files

| File | What it does |
|---|---|
| `plugins/planner/words.py` | Reads plain words |
| `plugins/planner/dates.py` | Days, times, repeats |
| `plugins/planner/book.py` | The notebook: to-dos, undo, which reminders are due |
| `web/backend/reminders.py` | The clock |
| `web/backend/toast.py`, `resend.py`, `autostart.py` | Notification, email, starting with Windows |
| `plugins/planner/jobs.py` | The notebook of jobs: times, what is due, what was allowed |
| `plugins/planner/__init__.py` | The chat tools and the permission card |
| `plugins/job-guard/` | The limits while a job runs |
| `web/backend/jobs.py` | Runs the jobs at their time and tells you |
| `web/src/chat/SideChat.tsx` | The chat beside a page |
| `web/backend/soon.py` | Calendar and bills beside the to-dos |
| `web/backend/planner.py`, `web/src/pages/PlannerPage.tsx`, `web/src/pages/planner/` | The page |
| `tests/test_planner.py`, `tests/test_reminders.py`, `tests/test_jobs.py` | The tests |
