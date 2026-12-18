import pytest
from shipfast.parsing import parse_weight, normalize_phone


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Empty values
        (None, None),
        ("", None),
        ("   ", None),
        # Valid formats & units
        ("1.5", 1.5),
        ("1,5", 1.5),
        ("2.25 kg", 2.25),
        ("0.7KG", 0.7),
        ("1500g", 1.5),
        ("1500 g", 1.5),
        ("  1234 G  ", 1.234),
        ("2\u00a0kg", 2.0),       # non-breaking space before unit
        # Rounding & boundary values (<= 0 parsed here, rejected in T4)
        ("1.2346", 1.235),
        ("0", 0.0),
        ("-0", 0.0),
        ("-1.5 kg", -1.5),
    ],
)
def test_parse_weight_valid(raw, expected):
    result = parse_weight(raw)
    assert result == expected
    if expected is not None:
        assert isinstance(result, float)


@pytest.mark.parametrize(
    "bad_input",
    [
        "1.5 lb",      # unsupported unit
        "1.2.3 kg",    # malformed number
        ".5 kg",       # missing leading digit
        "1. kg",       # trailing separator
        "heavy",       # non-numeric text
        "kg",          # unit only
        "n/a",         # not defined as empty for weight
        1.5,           # float instead of string
    ],
)
def test_parse_weight_invalid(bad_input):
    with pytest.raises(ValueError):
        parse_weight(bad_input)


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Valid Uzbek formats
        ("+998 90 123 45 67", "+998901234567"),
        ("90-123-45-67", "+998901234567"),
        ("8 90 123-45-67", "+998901234567"),
        ("998901234567", "+998901234567"),
        ("(90) 123 45 67", "+998901234567"),
        # Invalid / empty -> always None, never raises
        ("n/a", None),
        ("", None),
        ("   ", None),
        (None, None),
        ("12345", None),               # too short
        ("+7 999 123 45 67", None),    # 11 digits (not Uzbek)
        ("9 90 123 45 67", None),      # 10 digits not starting with 8
        ("123456789012", None),        # 12 digits not starting with 998
        ("9989012345678", None),       # 13 digits (too long)
        (901234567, None),             # int instead of string
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected