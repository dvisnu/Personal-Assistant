"""Amounts, dates and text for the finance plugin. No Hermes, no network, no files.

Amounts are whole numbers of the smallest unit (paise, cents): 0.1 + 0.2 isn't exactly 0.3 in a computer.
clean() keeps out what must never be in the notebook: card numbers, IBANs, PINs, CVVs, one-time codes.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

NO_DECIMALS = {"JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF", "PYG", "RWF"}
THREE_DECIMALS = {"BHD", "KWD", "OMR", "JOD", "TND", "IQD", "LYD"}
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}
MAX_MAJOR = 1_000_000_000_000  # a typing mistake, not an amount


# ---------------------------------------------------------------- amounts

def currency_code(value) -> str:
    code = str(value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError(f"'{str(value)[:20]}' is not a currency code: use three letters, like INR, EUR or USD")
    return code


def decimals(currency: str) -> int:
    return 0 if currency in NO_DECIMALS else 3 if currency in THREE_DECIMALS else 2


def number(value) -> Decimal:
    """1200, "1,200.50", "₹200", "Rs. 1,00,000", "1.234,56" -> Decimal. Raises ValueError."""
    if isinstance(value, bool) or value is None:
        raise ValueError("the amount is missing")
    if isinstance(value, (int, float)):
        text = str(value)
    else:
        m = re.fullmatch(r"\s*([+-]?)\s*(?:rs\.?|[a-z]{3}|[^\w\s.,+-])?\s*([+-]?[\d.,]*\d[.,]?)\s*(?:/-|rs\.?|[a-z]{3}|[^\w\s])?\s*", str(value), re.I)
        if not m:  # "2k", "1.5 lakh" and "1e5" would silently become another number
            raise ValueError(f"'{str(value)[:30]}' is not an amount: write the whole number, like 1500")
        text = (m[1] + m[2]).rstrip(".,")
        comma, dot = text.rfind(","), text.rfind(".")
        if comma > dot >= 0 or (dot < 0 and re.search(r"\d,\d{1,2}$", text) and text.count(",") == 1):
            text = text.replace(".", "").replace(",", ".")  # 1.234,56
        else:
            text = text.replace(",", "")
    try:
        result = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"'{str(value)[:30]}' is not an amount") from None
    if not result.is_finite() or abs(result) > MAX_MAJOR:
        raise ValueError(f"'{str(value)[:30]}' is not an amount")
    return result


def parse(value, currency: str, *, zero: bool = False) -> int:
    """An amount above 0 (or 0, if allowed), in the smallest unit."""
    minor = int((number(value) * 10 ** decimals(currency)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if minor < 0 or (minor == 0 and not zero):
        raise ValueError("the amount must be above 0")
    return minor


def show(minor: int, currency: str) -> str:
    """₹1,00,000 · $1,200.50 · -€3 · CHF 12"""
    places = decimals(currency)
    whole, rest = divmod(abs(minor), 10 ** places)
    digits = str(whole)
    if currency == "INR" and len(digits) > 3:  # lakh and crore
        head = digits[:-3]
        digits = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1] + [digits[-3:]])
    else:
        digits = f"{whole:,}"
    text = digits + (f".{rest:0{places}d}" if rest else "")
    return ("-" if minor < 0 else "") + (SYMBOLS.get(currency) or f"{currency} ") + text


def plain(minor: int, currency: str) -> str:
    """The way parse() reads it back: 431750 -> "4317.50"."""
    places = decimals(currency)
    return f"{Decimal(minor).scaleb(-places):.{places}f}"


def whole(minor: int, currency: str) -> int:
    """Without the small change, never rounded up: 4,317.80 -> 4,317."""
    unit = 10 ** decimals(currency)
    return minor // unit * unit


# ---------------------------------------------------------------- days and months

def day(value, today: date) -> date:
    text = str(value or "").strip().lower()
    if text in ("", "today"):
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    try:
        found = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"'{str(value)[:30]}' is not a date: use YYYY-MM-DD") from None
    if not 2000 <= found.year <= today.year + 60:
        raise ValueError(f"{found} can't be right: check the year")
    return found


def month(value, today: date) -> str:
    text = str(value or "").strip().lower()
    if text in ("", "this", "this month"):
        return f"{today:%Y-%m}"
    if text in ("last", "last month"):
        return shift(f"{today:%Y-%m}", -1)
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", text):
        raise ValueError(f"'{str(value)[:30]}' is not a month: use YYYY-MM")
    return text


def shift(m: str, by: int) -> str:
    n = int(m[:4]) * 12 + int(m[5:]) - 1 + by
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def first(m: str) -> date:
    return date(int(m[:4]), int(m[5:]), 1)


def last(m: str) -> date:
    return date(int(m[:4]), int(m[5:]), calendar.monthrange(int(m[:4]), int(m[5:]))[1])


def months_later(d: date, months: int, anchor: int) -> date:
    """The same day some months on. anchor remembers the 31st: 31 Jan -> 28 Feb -> 31 Mar."""
    m = shift(f"{d:%Y-%m}", months)
    return last(m).replace(day=min(anchor, last(m).day))


# ---------------------------------------------------------------- text, and what may never be in it

CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
CODE = re.compile(r"\b(?:cvv2?|cvc|otp|pin|mpin|password|passcode)\b\s*(?:is|no\.?|number|:|=|-)?\s*\d{3,8}\b", re.I)  # not "pin code 560001"
LONG = re.compile(r"(?<!\d)\d{9,}(?!\d)")
REFUSED = ("not saved: this contains what looks like {}. The finance notebook never keeps card numbers, account numbers, PINs or codes. "
           "Leave it out")


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _is_iban(text: str) -> bool:
    text = text.replace(" ", "")
    return 15 <= len(text) <= 34 and int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


def _tail(m: re.Match) -> str:
    return "…" + re.sub(r"\W", "", m.group())[-4:]


def tidy(text) -> str:
    """One line, no control or invisible characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())


def clean(value, name: str = "text", limit: int = 120) -> str:
    """Text the user gave. Refuses secrets; shortens other long numbers to their last 4 digits."""
    text = tidy(value)
    if any(_luhn(re.sub(r"\D", "", m.group())) for m in CARD.finditer(text)):
        raise ValueError(REFUSED.format("a card number"))
    if any(_is_iban(m.group()) for m in IBAN.finditer(text)):
        raise ValueError(REFUSED.format("a bank account number (IBAN)"))
    if CODE.search(text):
        raise ValueError(REFUSED.format("a PIN, password or code"))
    text = LONG.sub(_tail, text)
    if len(text) > limit:
        raise ValueError(f"{name} is longer than {limit} characters")
    return text


# A card the bank already masked: 411111XXXXXX1111, XXXX-XXXX-1111, **1111. The first digits aren't for us either.
HALF_MASKED = re.compile(r"(?<!\w)(?:\d{2,6}[\s-]?)?(?:[Xx*]{2,}[\s-]?)+\d{2,4}(?!\w)")


def mask(value, limit: int = 120) -> str:
    """Text from a bank statement: never refused, but every long number is cut to its last 4 digits."""
    text = IBAN.sub(lambda m: _tail(m) if _is_iban(m.group()) else m.group(), tidy(value))
    text = CODE.sub("", CARD.sub(_tail, HALF_MASKED.sub(lambda m: f"…{m.group()[-4:]}", text)))
    return tidy(re.sub(r"(?<!\d)\d{6,}(?!\d)", _tail, text))[:limit]


def words(text: str) -> str:
    """What two descriptions are compared by: 'SWIGGY*Order 4431' and 'Swiggy order' are the same."""
    return " ".join(re.findall(r"[^\W\d_]+", text.lower()))


def windows_currency() -> Optional[str]:
    """The currency of the Windows region settings. Asks Windows directly: Python's setlocale() would change it for all of Hermes."""
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(10)
        if ctypes.windll.kernel32.GetLocaleInfoEx(None, 0x15, buffer, 10):  # LOCALE_SINTLSYMBOL
            return currency_code(buffer.value)
    except (AttributeError, OSError, ValueError):
        pass
    return None
