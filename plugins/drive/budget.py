"""How many searches one request may make, enforced in code.

The drive SOUL says "at most 5 searches", but in a live test the model kept inventing words (car,
garage, tyre, spare parts...) for more than 25 searches and 15 minutes. Past the limit the tool
doesn't contact Google: it tells the model to answer from what it has. This is a normal result and
not a block: the model would report a block as "you denied permission".
"""
from __future__ import annotations

import threading

SEARCHES, PAGES = 6, 20
STOP = ("Search limit reached for this request: this search was NOT run. Don't search again. Answer now from the "
        "results you already have (you may still read a file you found), or say it was not found and list the words you tried.")


class SearchBudget:
    def __init__(self):
        self.lock = threading.Lock()
        self.turn: dict[str, str] = {}              # session -> its current request
        self.used: dict[tuple[str, bool], int] = {}  # (session, is it a next page?) -> count

    def start(self, session: str, turn: str) -> None:
        """Called by the hook before each search: a new message from the user gets a new budget."""
        with self.lock:
            if session and turn and self.turn.get(session) != turn:
                self.turn[session] = turn
                self.used.pop((session, False), None)
                self.used.pop((session, True), None)

    def spend(self, session: str, page: bool = False) -> bool:
        """False: over the limit. Next pages of one list have their own, larger limit."""
        if not session:
            return True
        with self.lock:
            used = self.used.get((session, page), 0)
            if used >= (PAGES if page else SEARCHES):
                return False
            self.used[(session, page)] = used + 1
            return True
