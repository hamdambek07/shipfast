from decimal import Decimal
import pytest
from shipfast.parsing import parse_amount


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Empty / null values
        (None, None),
        ("", None),
        ("   ", None),
        ("-", None),
        ("n/a", None),
        ("NA", None),
        ("null", None),
        ("None", None),
        # Non-string inputs
        (100, Decimal("100.00")),
        (Decimal("12.5"), Decimal("12.50")),
        (Decimal("12.50"), Decimal("12.50")),
        # Currency tokens and whitespace (including non-breaking spaces)
        ("$12.50", Decimal("12.50")),
        ("98 000 so'm", Decimal("98000.00")),
        ("98\u00a0000\u202f\u2009som", Decimal("98000.00")),
        ("1500 UZS", Decimal("1500.00")),
        ("45.2 kzt", Decimal("45.20")),
        # Separators & thousands grouping
        ("125 000", Decimal("125000.00")),
        ("1,250.50", Decimal("1250.50")),
        ("1.250,50", Decimal("1250.50")),
        ("12,50", Decimal("12.50")),
        ("12,5", Decimal("12.50")),
        ("125,000", Decimal("125000.00")),
        ("1.250.000", Decimal("1250000.00")),
        # Negative sign
        ("-12,5", Decimal("-12.50")),
        ("-$1,200.00", Decimal("-1200.00")),
    ],
)
def test_parse_amount_valid(raw, expected):
    result = parse_amount(raw)
    assert result == expected
    if expected is not None:
        assert isinstance(result, Decimal)
        assert result.as_tuple().exponent == -2


@pytest.mark.parametrize(
    "bad_input",
    [
        "12.3456",         # > 2 decimal places
        "12,34,567",       # invalid thousands grouping
        "abc",             # not a number
        "12.34.56",        # repeated separator with 2-digit groups
        Decimal("1.234"),  # > 2 decimal places on Decimal
        True,              # bool should be rejected
        12.5,              # float is not in accepted non-string types
    ],
)
def test_parse_amount_invalid(bad_input):
    with pytest.raises(ValueError):
        parse_amount(bad_input)