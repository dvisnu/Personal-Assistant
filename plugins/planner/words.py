"""Reads a to-do the way you'd say it: "pay the hostel fees tomorrow at 6, an hour before #college".

No AI: it is instant, free and always gives the same answer. Each rule takes its words out of the text; what is left
is the title. When in doubt a word stays in the title: a wrong day is worse than a title with one word too many. The
page shows what was understood while you type.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

if __package__:
    from . import dates
else:  # tests
    import dates

NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a couple of": 2}
NUMBER = r"(\d{1,3}|half an|a couple of|an?|one|two|three|four|five|six|seven|eight|nine|ten)"
UNIT = r"(min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?|months?)"
WEEKDAY = r"(mon|tue|tues|wed|weds|thu|thur|thurs|fri|sat|sun|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
MONTH_NO = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
START = re.compile(r"^\s*(?:(?:hey|please|pls|can you|could you)\s+)*(?:(?:remind me|set (?:a )?reminder|(?:a )?reminder|add (?:a )?(?:to-?do|task)|(?:to-?do|task))\b\s*[:,]?\s*(?:to|about|that|for)?\s+)?", re.I)
PART = {"morning": "am", "afternoon": "pm", "evening": "pm", "night": "pm"}
PART_TIME = {"morning": "09:00", "afternoon": "15:00", "evening": "18:00", "night": "20:00"}


def _count(text: str) -> float:
    text = " ".join(text.lower().split())
    return 0.5 if text == "half an" else NUMBERS[text] if text in NUMBERS else int(text)


def _minutes(n: float, unit: str) -> int:
    u = unit.lower()
    return round(n * (1 if u.startswith("mi") else 60 if u.startswith("h") else 10080 if u.startswith("w") else 43200 if u.startswith("mo") else 1440))


def _weekday(name: str) -> int:
    return ("mon", "tue", "wed", "thu", "fri", "sat", "sun").index(name[:3].lower())


def _date(year: int, month: int, d: int, today: date, year_said: bool) -> date | None:
    """None if there is no such day. Without a year: the next time it comes."""
    for y in (year,) if year_said else range(today.year, today.year + 9):  # 29 Feb can be 8 years away
        try:
            found = date(y, month, d)
        except ValueError:
            continue
        if year_said or found >= today:
            return found
    return None


class _Reader:
    def __init__(self, text: str, now: datetime, lists):
        self.s, self.now, self.today, self.lists = f" {text} ", now, now.date(), list(lists)
        self.date: date | None = None
        self.time = self.rep = self.list = self.part = ""
        self.remind: int | None = None
        self.said_remind = False

    def take(self, pattern: str, use) -> bool:
        """The first match that `use` accepts (doesn't answer False) is cut out."""
        for m in re.finditer(pattern, self.s, re.I):
            if use(m) is not False:
                self.s = f"{self.s[:m.start()]} {self.s[m.end():]}"
                return True
        return False

    # ---- one method per kind of words

    def tag(self, m):
        name = m[1].replace("_", " ")
        self.list = next((x for x in self.lists if x.lower() == name.lower()), name[:1].upper() + name[1:])

    def before(self, m):
        self.remind, self.said_remind = _minutes(_count(m[1]), m[2]), True

    def silent(self, _m):
        self.remind, self.said_remind = None, True

    def within(self, m):
        n, unit = _count(m[1]), m[2].lower()
        if unit.startswith("mo"):
            self.date = dates.months_on(self.today, int(n), self.today.day)
        elif unit[0] in "dw":
            self.date = self.today + timedelta(minutes=_minutes(n, unit))
        else:
            at = self.now + timedelta(minutes=_minutes(n, unit))
            self.date, self.time = at.date(), f"{at:%H:%M}"

    def every_part(self, m):
        self.rep, self.part = "day", m[1].lower()

    def every_days(self, m):
        days = sorted({_weekday(w) for w in re.findall(WEEKDAY, m[0], re.I)})
        if len(days) == 1:
            self.rep, self.date = "week", self.coming(days[0])
        else:
            self.rep = dates.repeat("days " + ",".join(map(str, days)))

    def coming(self, weekday: int) -> date:
        return self.today + timedelta(days=(weekday - self.today.weekday() - 1) % 7 + 1)

    def on_weekday(self, m):
        if not m[1] and len(m[2]) < 6 and m[2].lower() != "friday":  # "sat" and "sun" alone are words too
            return False
        self.date = self.coming(_weekday(m[2]))

    def set_date(self, d: date | None):
        if d is None:
            return False
        self.date = d

    def goes_on(self, m) -> bool:
        """The next word belongs to the number: "1/2 of the bill", "the 3rd grade"."""
        return re.match(r"\s(?!(?:at|by|in|to|every|each|with|about|from)\s)[a-z]", self.s[m.end():], re.I) is not None

    def ordinal(self, m):
        d = int(m[1])
        if not 1 <= d <= 31 or not re.match(r"\s(?:on|by|due|every)\s", m[0], re.I) and self.goes_on(m):
            return False
        for n in range(3):  # the next month that has this day
            first = dates.months_on(self.today.replace(day=1), n, 1)
            if d <= calendar.monthrange(first.year, first.month)[1] and first.replace(day=d) >= self.today:
                return self.set_date(first.replace(day=d))
        return False

    def numeric(self, m):
        if not m[3] and re.match(r"\s\d", m[0]) and self.goes_on(m):
            return False
        d, month = int(m[1]), int(m[2])
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else self.today.year
        return self.set_date(_date(year, month, d, self.today, bool(m[3]))) if 1 <= month <= 12 else False

    def set_part(self, m):
        self.part = m[1].lower()

    def twelve(self, m):
        h, minute = int(m[1]), int(m[2] or 0)
        if not 1 <= h <= 12 or minute > 59:
            return False
        self.time = f"{h % 12 + (12 if m[3].lower().startswith('p') else 0):02}:{minute:02}"

    def plain_time(self, m):
        h, minute = int(m[1]), int(m[2] or 0)
        if h > 23 or minute > 59:
            return False
        if h < 12 and len(m[1]) < 2 or h in (10, 11):
            if PART.get(self.part) == "pm" or not self.part and 1 <= h <= 7:  # "at 6" is six in the evening, "at 06:00" isn't
                h += 12
        self.time = f"{h:02}:{minute:02}"

    def read(self) -> dict:
        t, today = self.take, self.today
        t(r"\s#([\w-]+)", self.tag)
        t(rf",?\s(?:and\s)?(?:remind me\s|(?:with a\s)?reminder\s)?{NUMBER}\s*{UNIT}\s(?:before|earlier|ahead)\b", self.before)
        t(r",?\s(?:no reminder|without (?:a )?reminder|don'?t remind me)\b", self.silent)
        # repeats
        t(rf"\s(?:every|each)\s{WEEKDAY}s?(?:\s?(?:,|and|&)\s?(?:and\s)?{WEEKDAY}s?)*\b", self.every_days)
        t(r"\s(?:every|each)\s(morning|afternoon|evening|night)\b", self.every_part)
        for pattern, rep in ((r"\s(?:every\s?day|each day|daily)\b", "day"), (r"\s(?:every weekday|(?:on )?weekdays|monday to friday)\b", "weekdays"),
                             (r"\s(?:every weekend|(?:on )?weekends)\b", "days 5,6"), (r"\s(?:every (?:2|two|other|second) weeks?)\b", "2 weeks"), (r"\s(?:every week|weekly)\b", "week"),
                             (r"\s(?:every (?:3|three) months|every quarter|quarterly)\b", "3 months"), (r"\s(?:every (?:6|six) months)\b", "6 months"),
                             (r"\s(?:every month|each month|monthly)\b", "month"), (r"\s(?:every year|yearly|annually)\b", "year")):
            if not self.rep:
                t(pattern, lambda m, rep=rep: setattr(self, "rep", rep))
        # days
        t(rf"\sin\s{NUMBER}\s*{UNIT}(?:\stime)?\b", self.within)
        by = r"(?:on\s|by\s|due\s|for\s)?"
        for pattern, days in ((rf"\s{by}(?:the )?day after tomorrow\b", 2), (rf"\s{by}(?:tomorrow|tmrw|tmr|tomo)\b", 1), (rf"\s{by}today\b", 0)):
            if not self.date:
                t(pattern, lambda m, n=days: self.set_date(today + timedelta(days=n)))
        if not self.date:
            t(r"\s(tonight)\b", lambda m: (self.set_date(today), setattr(self, "part", "night"))[0])
        if not self.date:
            t(rf"\s{by}(\d{{4}})-(\d\d)-(\d\d)\b", lambda m: self.set_date(_date(int(m[1]), int(m[2]), int(m[3]), today, True) if 1 <= int(m[2]) <= 12 and 2000 <= int(m[1]) < 2100 else None))
        if not self.date:
            t(rf"\s{by}(?:the )?(\d{{1,2}})(?:st|nd|rd|th)?(?: of)?\s{MONTH}\b(?:,?\s(20\d\d)\b)?", lambda m: self.set_date(_date(int(m[3] or today.year), MONTH_NO[m[2][:3].lower()], int(m[1]), today, bool(m[3]))))
        if not self.date:
            t(rf"\s{by}{MONTH}\s(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?:,?\s(20\d\d)\b)?", lambda m: self.set_date(_date(int(m[3] or today.year), MONTH_NO[m[1][:3].lower()], int(m[2]), today, bool(m[3]))))
        if not self.date:
            t(rf"\s{by}(\d{{1,2}})/(\d{{1,2}})(?:/(\d{{4}}|\d\d))?(?![\d/])", self.numeric)
        if not self.date:
            t(r"\s(?:(?:on|by|due|every)\s(?:the\s)?|the\s)(\d{1,2})(?:st|nd|rd|th)\b", self.ordinal)
        if not self.date:
            t(r"\s(?:by |at )?(?:the )?end of (?:the |this )?month\b", lambda m: self.set_date(today.replace(day=calendar.monthrange(today.year, today.month)[1])))
        if not self.date:
            t(r"\s(?:this|at the|on the) weekend\b", lambda m: self.set_date(today if today.weekday() > 4 else self.coming(5)))
        if not self.date:
            t(r"\s(?:by )?next week\b", lambda m: self.set_date(today + timedelta(days=7)))
        if not self.date:
            t(r"\s(?:by )?next month\b", lambda m: self.set_date(dates.months_on(today, 1, today.day)))
        if not self.date:
            t(rf"\s(on|by|due|this|next|coming|for)?\s?{WEEKDAY}\b", self.on_weekday)
        # times
        t(r"\s(?:in the |this |at )?(morning|afternoon|evening|night)\b", self.set_part)
        at = r"(?:,\s?)?(?:at\s|by\s|@\s?)?"
        until = r"(?:\s?(?:-|–|to|till|until)\s?\d{1,2}(?:[:.]\d\d)?\s?(?:am|pm)?\b)?"  # "3pm-4pm": a to-do has no end
        t(rf"\s{at}(\d{{1,2}})(?:[:.](\d\d))?\s?(am|pm|a\.m\.|p\.m\.)(?!\w){until}", self.twelve)
        if not self.time:
            t(rf"\s{at}(noon|midday)\b", lambda m: setattr(self, "time", "12:00"))
        if not self.time:
            t(r"\s(?:at\s|by\s|@\s?)(\d{1,2})(?::(\d\d))?(?:\so'?clock)?\b(?![\d/.:%-])", self.plain_time)
        if not self.time:
            t(r"\s(\d{1,2}):(\d\d)\b", self.plain_time)
        return self.result()

    def result(self) -> dict:
        if self.part and not self.time:
            self.time = PART_TIME[self.part]
        passed = (self.time or dates.MORNING) <= f"{self.now:%H:%M}"
        if not self.date and (self.time or self.rep):
            self.date = self.today + timedelta(days=1 if passed else 0)
        if self.date and self.rep:
            self.date = dates.fits(self.date, self.rep)
        if not self.said_remind:
            self.remind = 0
        title = START.sub("", self.s, count=1)
        title = title if title.strip(" ,;:-") else self.s
        title = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(title.split())).strip(" ,;:-")
        title = re.sub(r"\s(?:is|and|on|at|by)$", "", title) if self.date else title  # "Mia's birthday is (on 3 Feb)"
        return {"title": title[:1].upper() + title[1:], "date": self.date.isoformat() if self.date else None, "time": self.time, "remind": self.remind if self.date else None, "rep": self.rep, "list": self.list,
                "quiet": self.said_remind and self.remind is None}


def read(text: str, now: datetime, lists=()) -> dict:
    return _Reader(" ".join(str(text or "").split())[:500], now, lists).read()
