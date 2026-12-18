import datetime as dt
import pytest
from shipfast.parsing import parse_datetime, parse_date


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Empty values
        (None, None),
        ("", None),
        ("   ", None),
        # Naive Tashkent formats (with/without seconds, space vs T, surrounding spaces)
        ("2026-11-11 09:15:30", dt.datetime(2026, 11, 11, 9, 15, 30)),
        ("  2026-11-11 09:15  ", dt.datetime(2026, 11, 11, 9, 15)),
        ("2026-11-11T09:15:30", dt.datetime(2026, 11, 11, 9, 15, 30)),
        ("2026-11-11T09:15", dt.datetime(2026, 11, 11, 9, 15)),
        ("11.11.2026 09:15:30", dt.datetime(2026, 11, 11, 9, 15, 30)),
        ("11.11.2026 09:15", dt.datetime(2026, 11, 11, 9, 15)),
        ("11/25/2026 14:30:00", dt.datetime(2026, 11, 25, 14, 30, 0)),
        ("11/25/2026 14:30", dt.datetime(2026, 11, 25, 14, 30)),
        # Timezone conversions -> naive Tashkent (UTC+5)
        ("2026-11-11T00:00:00Z", dt.datetime(2026, 11, 11, 5, 0, 0)),
        ("2026-11-11T04:16:56+05:00", dt.datetime(2026, 11, 11, 4, 16, 56)),
        ("2026-11-11T23:00:00+03:00", dt.datetime(2026, 11, 12, 1, 0, 0)),  # crosses midnight
        ("2026-11-11T04:16:56.500000Z", dt.datetime(2026, 11, 11, 9, 16, 56, 500000)),
        # Unix epoch seconds (9-11 digits)
        ("946684800", dt.datetime(2000, 1, 1, 5, 0, 0)),      # 9 digits
        ("1794355200", dt.datetime(2026, 11, 11, 5, 0, 0)),   # 10 digits
    ],
)
def test_parse_datetime_valid(raw, expected):
    result = parse_datetime(raw)
    assert result == expected
    if expected is not None:
        assert result.tzinfo is None  # must be naive


@pytest.mark.parametrize(
    "bad_input",
    [
        "31.11.2026 10:00",     # impossible date (Nov has 30 days)
        "25/11/2026 10:00",     # invalid US MM/DD/YYYY (month 25)
        "2026-11-11",           # date without time
        "12345678",             # 8 digits (too short for epoch)
        "123456789012",         # 12 digits (milliseconds, not seconds)
        "2026-11-11T04:00+25:00",  # invalid timezone offset
        "not-a-date",
        1794355200,             # int instead of string
    ],
)
def test_parse_datetime_invalid(bad_input):
    with pytest.raises(ValueError):
        parse_datetime(bad_input)


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("2026-11-25", dt.date(2026, 11, 25)),
        ("25.11.2026", dt.date(2026, 11, 25)),
        ("11/25/2026", dt.date(2026, 11, 25)),
        ("  2026-11-25  ", dt.date(2026, 11, 25)),
    ],
)
def test_parse_date_valid(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize(
    "bad_input",
    [
        "31.11.2026",           # impossible date
        "25/11/2026",           # invalid US MM/DD/YYYY
        "2026-11-25 10:00",     # datetime instead of date
        "2026/11/25",           # unsupported separator
        20261125,               # int instead of string
    ],
)
def test_parse_date_invalid(bad_input):
    with pytest.raises(ValueError):
        parse_date(bad_input)