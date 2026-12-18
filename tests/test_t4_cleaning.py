import datetime as dt
from decimal import Decimal

import pandas as pd
import pytest

from shipfast.cleaning import CLEAN_COLUMNS, clean_shipments

CARRIERS = [
    {"code": "SWF", "name": "Swift", "active": True},
    {"code": "ORZ", "name": "Orzu", "active": False},  # inactive must still be valid
]

CITIES = {
    "Tashkent": ["toshkent", "ТАШКЕНТ"],
    "Bukhara": ["buxoro", "Бухара"],
}


def _row(**overrides):
    base = {
        "shipment_id": "SF-001",
        "customer_phone": "+998 90 123 45 67",
        "carrier_code": "SWF",
        "origin_city": "Tashkent",
        "dest_city": "Bukhara",
        "created_at": "2026-11-10 10:00:00",
        "promised_date": "2026-11-15",
        "weight_kg": "1.5",
        "cost": "100 000",
        "currency": "uzs",
        "status": "Delivered",
        "updated_at": "2026-11-11 10:00:00",
    }
    base.update(overrides)
    return base


def test_missing_id_and_row_numbers():
    raw = pd.DataFrame([
        _row(shipment_id=""),
        _row(shipment_id="   "),
        _row(shipment_id=" SF-001 "),
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert clean["shipment_id"].tolist() == ["SF-001"]
    assert rejects.to_dict("records") == [
        {"row": 1, "shipment_id": "", "reason": "MISSING_ID"},
        {"row": 2, "shipment_id": "", "reason": "MISSING_ID"},
    ]


def test_dedup_keeps_latest_and_later_row_wins_ties():
    raw = pd.DataFrame([
        _row(shipment_id="SF-001", status="created", updated_at="2026-11-10 12:00:00"),
        _row(shipment_id="SF-001", status="in transit", updated_at="2026-11-10 10:00:00"),  # older, ignored
        _row(shipment_id="SF-001", status="delivered", updated_at="2026-11-10 12:00:00"),   # tie, later wins
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert rejects.empty
    assert len(clean) == 1
    assert clean.loc[0, "status"] == "delivered"


def test_latest_invalid_rejects_even_if_older_valid():
    raw = pd.DataFrame([
        _row(shipment_id="SF-002", cost="50 000", updated_at="2026-11-10 10:00:00"),
        _row(shipment_id="SF-002", cost="-10", updated_at="2026-11-11 10:00:00"),
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert clean.empty
    assert rejects.to_dict("records") == [
        {"row": 2, "shipment_id": "SF-002", "reason": "BAD_COST"},
    ]


@pytest.mark.parametrize(
    "overrides, expected_reason",
    [
        # BAD_DATE beats BAD_WEIGHT (and everything below)
        ({"created_at": "", "weight_kg": "-1", "cost": "-5", "carrier_code": "ZZZ", "origin_city": "Mars", "status": "nope"}, "BAD_DATE"),
        # BAD_WEIGHT beats BAD_COST
        ({"weight_kg": "0", "cost": "-5", "carrier_code": "ZZZ", "origin_city": "Mars", "status": "nope"}, "BAD_WEIGHT"),
        # BAD_COST beats UNKNOWN_CARRIER
        ({"cost": "n/a", "carrier_code": "ZZZ", "origin_city": "Mars", "status": "nope"}, "BAD_COST"),
        # UNKNOWN_CARRIER beats UNKNOWN_CITY
        ({"carrier_code": "ZZZ", "origin_city": "Mars", "status": "nope"}, "UNKNOWN_CARRIER"),
        # UNKNOWN_CITY beats BAD_STATUS
        ({"dest_city": "Mars", "status": "nope"}, "UNKNOWN_CITY"),
        # BAD_STATUS alone
        ({"status": "pending"}, "BAD_STATUS"),
    ],
)
def test_validation_priority_order(overrides, expected_reason):
    raw = pd.DataFrame([_row(**overrides)])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert clean.empty
    assert rejects.to_dict("records") == [
        {"row": 1, "shipment_id": "SF-001", "reason": expected_reason},
    ]


def test_boundary_values_and_promised_date():
    raw = pd.DataFrame([
        _row(shipment_id="SF-OK", promised_date=""),                    # empty promised_date is allowed
        _row(shipment_id="SF-BAD-P", promised_date="31.11.2026"),       # invalid promised_date -> BAD_DATE
        _row(shipment_id="SF-NEG-W", weight_kg="-2 kg"),                # <= 0 -> BAD_WEIGHT
        _row(shipment_id="SF-ZERO-C", cost="0"),                        # <= 0 -> BAD_COST
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert clean["shipment_id"].tolist() == ["SF-OK"]
    assert clean.loc[0, "promised_date"] is None
    assert rejects.to_dict("records") == [
        {"row": 2, "shipment_id": "SF-BAD-P", "reason": "BAD_DATE"},
        {"row": 3, "shipment_id": "SF-NEG-W", "reason": "BAD_WEIGHT"},
        {"row": 4, "shipment_id": "SF-ZERO-C", "reason": "BAD_COST"},
    ]


def test_inactive_carrier_city_casefold_status_and_invalid_phone():
    raw = pd.DataFrame([
        _row(
            shipment_id="SF-1",
            customer_phone="not-a-phone",
            carrier_code=" orz ",
            origin_city="ТАШКЕНТ",
            dest_city="  buxoro ",
            weight_kg="1500g",
            cost="$12.50",
            currency=" usd ",
            status=" Canceled ",
        ),
        _row(shipment_id="SF-2", status=" IN-TRANSIT "),
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert rejects.empty
    r1 = clean.iloc[0]
    assert r1["customer_phone"] is None
    assert r1["carrier_code"] == "ORZ"
    assert r1["origin_city"] == "Tashkent"
    assert r1["dest_city"] == "Bukhara"
    assert r1["weight_kg"] == 1.5
    assert r1["cost"] == Decimal("12.50")
    assert r1["currency"] == "USD"
    assert r1["status"] == "cancelled"
    assert clean.iloc[1]["status"] == "in_transit"


def test_output_schema_types_and_sorting():
    raw = pd.DataFrame([
        _row(shipment_id="SF-020", cost="25,5"),
        _row(shipment_id="SF-010", customer_phone="n/a", promised_date="25.11.2026"),
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert list(clean.columns) == CLEAN_COLUMNS
    assert list(rejects.columns) == ["row", "shipment_id", "reason"]
    assert clean["shipment_id"].tolist() == ["SF-010", "SF-020"]
    assert clean.loc[0, "customer_phone"] is None
    assert clean.loc[0, "promised_date"] == dt.date(2026, 11, 25)
    assert isinstance(clean.loc[1, "cost"], Decimal)
    assert isinstance(clean.loc[1, "weight_kg"], float)
    created_at = clean.loc[0, "created_at"]
    assert isinstance(created_at, dt.datetime)
    assert created_at.tzinfo is None


def test_empty_raw_and_non_default_index():
    empty_raw = pd.DataFrame(columns=list(_row().keys()))
    clean, rejects = clean_shipments(empty_raw, CARRIERS, CITIES)
    assert list(clean.columns) == CLEAN_COLUMNS
    assert list(rejects.columns) == ["row", "shipment_id", "reason"]
    assert clean.empty and rejects.empty

    sliced = pd.DataFrame([_row(shipment_id=""), _row(shipment_id="SF-1")])
    sliced.index = [10, 20]
    _, rejects2 = clean_shipments(sliced, CARRIERS, CITIES)
    assert rejects2["row"].tolist() == [1]