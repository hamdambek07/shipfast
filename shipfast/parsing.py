"""T1–T3: parsing helpers. Rules: TASKS.md and DATASET.md."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

_EMPTY_VALUES = {"", "-", "n/a", "na", "null", "none"}
_CURRENCY_RE = re.compile(r"(?:so'm|som|uzs|usd|kzt)", re.IGNORECASE)
_SPACE_RE = re.compile(r"[\s\u00a0\u202f\u2009]+")
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:,\d{3})*$")

_TASHKENT_TZ = dt.timezone(dt.timedelta(hours=5))
_EPOCH_RE = re.compile(r"^\d{9,11}$")
_OFFSET_RE = re.compile(r"[+-]\d{2}:\d{2}$")
_NAIVE_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
)
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%m/%d/%Y",
)

_WEIGHT_RE = re.compile(r"^(-?\d+(?:[.,]\d+)?)\s*(kg|g)?$", re.IGNORECASE)
_NON_DIGIT_RE = re.compile(r"[^0-9]")


def _validate_and_normalize_separators(num_str: str) -> str:
    """Convert an unsigned numeric string (only digits, '.', ',') into standard Decimal text."""
    has_dot = "." in num_str
    has_comma = "," in num_str

    if has_dot and has_comma:
        # The separator that appears LAST is the decimal separator
        if num_str.rfind(".") > num_str.rfind(","):
            dec_sep, thou_sep = ".", ","
        else:
            dec_sep, thou_sep = ",", "."

        parts = num_str.split(dec_sep)
        if len(parts) != 2:
            raise ValueError(f"Invalid decimal format: {num_str!r}")
        int_part, frac_part = parts
        if not frac_part.isdigit() or len(frac_part) > 2:
            raise ValueError(f"Invalid decimal places: {num_str!r}")
        if not _THOUSANDS_RE.match(int_part.replace(thou_sep, ",")):
            raise ValueError(f"Invalid thousands grouping: {num_str!r}")
        return f"{int_part.replace(thou_sep, '')}.{frac_part}"

    if has_dot or has_comma:
        sep = "." if has_dot else ","
        count = num_str.count(sep)

        if count == 1:
            int_part, frac_part = num_str.split(sep)
            if not int_part.isdigit() or not frac_part.isdigit():
                raise ValueError(f"Invalid number: {num_str!r}")
            # 1 or 2 digits after the separator -> decimal separator
            if len(frac_part) in (1, 2):
                return f"{int_part}.{frac_part}"
            # Exactly 3 digits after the separator -> thousands separator
            if len(frac_part) == 3:
                if not _THOUSANDS_RE.match(num_str.replace(sep, ",")):
                    raise ValueError(f"Invalid thousands grouping: {num_str!r}")
                return num_str.replace(sep, "")
            raise ValueError(f"Too many decimal places: {num_str!r}")

        # Appears more than once -> thousands separator
        if not _THOUSANDS_RE.match(num_str.replace(sep, ",")):
            raise ValueError(f"Invalid thousands grouping: {num_str!r}")
        return num_str.replace(sep, "")

    if not num_str.isdigit():
        raise ValueError(f"Invalid number: {num_str!r}")
    return num_str


def parse_amount(value) -> Decimal | None:
    """T1. A money string (or int/Decimal) -> Decimal with exactly 2 decimals, None if empty, ValueError if invalid."""
    if value is None:
        return None

    # Handle int and Decimal directly (exclude bool, which subclasses int in Python)
    if isinstance(value, bool):
        raise ValueError(f"Boolean is not a valid amount: {value!r}")
    if isinstance(value, (int, Decimal)):
        try:
            d = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid numeric amount: {value!r}") from exc
        if not d.is_finite():
            raise ValueError(f"Non-finite amount: {value!r}")
        exp = d.as_tuple().exponent
        if isinstance(exp, int) and exp < -2:
            raise ValueError(f"More than 2 decimal places: {value!r}")
        return d.quantize(Decimal("0.01"))

    if not isinstance(value, str):
        raise ValueError(f"Unsupported type for amount: {type(value).__name__}")

    # Empty check
    stripped = value.strip()
    if stripped.lower() in _EMPTY_VALUES:
        return None

    # Remove whitespace (including non-breaking spaces), '$', and currency tokens
    cleaned = _SPACE_RE.sub("", stripped)
    cleaned = cleaned.replace("$", "")
    cleaned = _CURRENCY_RE.sub("", cleaned)

    if not cleaned:
        raise ValueError(f"No digits found in amount: {value!r}")

    # Optional leading minus sign
    negative = False
    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]

    normalized = _validate_and_normalize_separators(cleaned)
    try:
        result = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"Could not convert to Decimal: {value!r}") from exc

    if negative:
        result = -result

    return result.quantize(Decimal("0.01"))


def parse_datetime(value) -> dt.datetime | None:
    """T2. Any supported timestamp -> NAIVE datetime in Tashkent local time (UTC+5). None if empty."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Unsupported type for datetime: {type(value).__name__}")

    text = value.strip()
    if not text:
        return None

    # 1. Unix epoch seconds (9 to 11 digits) -> UTC -> naive Tashkent time
    if _EPOCH_RE.match(text):
        ts = int(text)
        try:
            utc_dt = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError(f"Invalid epoch timestamp: {value!r}") from exc
        return utc_dt.astimezone(_TASHKENT_TZ).replace(tzinfo=None)

    # 2. Timezone-aware ISO string (ends in Z or has +HH:MM / -HH:MM offset)
    if text.endswith(("Z", "z")) or _OFFSET_RE.search(text):
        try:
            aware_dt = dt.datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"Invalid timezone-aware datetime: {value!r}") from exc
        if aware_dt.tzinfo is None:
            raise ValueError(f"Missing timezone info: {value!r}")
        return aware_dt.astimezone(_TASHKENT_TZ).replace(tzinfo=None)

    # 3. Naive local formats (already Tashkent time)
    for fmt in _NAIVE_DATETIME_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue

    raise ValueError(f"Invalid datetime format: {value!r}")


def parse_date(value) -> dt.date | None:
    """T2. YYYY-MM-DD, DD.MM.YYYY or MM/DD/YYYY -> date. None if empty."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Unsupported type for date: {type(value).__name__}")

    text = value.strip()
    if not text:
        return None

    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Invalid date format: {value!r}")


def parse_weight(value) -> float | None:
    """T3. '1.5', '1,5', '2.25 kg', '1500g' -> kilograms rounded to 3 decimals. None if empty."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Unsupported type for weight: {type(value).__name__}")

    text = value.strip()
    if not text:
        return None

    match = _WEIGHT_RE.match(text)
    if not match:
        raise ValueError(f"Invalid weight format: {value!r}")

    num_str, unit = match.group(1), match.group(2)
    kg = float(num_str.replace(",", "."))

    if unit and unit.lower() == "g":
        kg /= 1000.0

    result = round(kg, 3)
    return 0.0 if result == 0.0 else result



def normalize_phone(value) -> str | None:
    """T3. Any Uzbek phone spelling -> '+998XXXXXXXXX', or None if it isn't a valid Uzbek number."""
    if value is None or not isinstance(value, str):
        return None

    digits = _NON_DIGIT_RE.sub("", value)

    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}"
    if len(digits) == 9:
        return f"+998{digits}"
    if len(digits) == 10 and digits.startswith("8"):
        return f"+998{digits[1:]}"

    return None
    raise NotImplementedError
