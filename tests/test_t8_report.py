import datetime as dt
from decimal import Decimal

import pandas as pd

from shipfast.report import REPORT_COLUMNS, carrier_report

CARRIERS = [
    {"code": "SWF", "name": "Swift", "active": True},
    {"code": "orz", "name": "Orzu", "active": False},
    {"code": "AZN", "name": "Azon", "active": True},
]


def _ship(sid, code, cost, currency="USD", status="in_transit", day=dt.datetime(2026, 11, 10, 9, 0)):
    return {
        "shipment_id": sid,
        "carrier_code": code,
        "created_at": day,
        "cost": Decimal(str(cost)),
        "currency": currency,
        "status": status,
    }


def _met(sid, delivered_at=None, transit_hours=None, on_time=None):
    return {
        "shipment_id": sid,
        "delivered_at": delivered_at,
        "transit_hours": transit_hours,
        "on_time": on_time,
    }


def test_columns_sorting_and_empty_carrier_included():
    clean = pd.DataFrame([_ship("SF-1", "SWF", "10.00")])
    metrics = pd.DataFrame([_met("SF-1", dt.datetime(2026, 11, 11, 9, 0), 24.0, True)])

    report = carrier_report(clean, metrics, CARRIERS, lambda d, c: 1.0)
    assert list(report.columns) == REPORT_COLUMNS
    assert report["carrier_code"].tolist() == ["AZN", "ORZ", "SWF"]

    rows = report.to_dict("records")
    assert rows[0] == {
        "carrier_code": "AZN",
        "carrier_name": "Azon",
        "shipments": 0,
        "delivered": 0,
        "on_time_rate": None,
        "avg_transit_hours": None,
        "revenue_usd": 0.0,
    }
    assert rows[1]["carrier_code"] == "ORZ"
    assert rows[1]["shipments"] == 0
    assert rows[1]["revenue_usd"] == 0.0


def test_cancelled_shipments_excluded_from_every_column_and_get_rate():
    calls = []

    def fake_rate(day, currency):
        calls.append((day, currency))
        return 10000.0 if currency == "UZS" else 1.0

    clean = pd.DataFrame([
        _ship("SF-1", "SWF", "100000.00", currency="UZS", status="cancelled"),
        _ship("SF-2", "SWF", "25000.00", currency="UZS", status="in_transit"),
    ])
    metrics = pd.DataFrame([
        _met("SF-1", dt.datetime(2026, 11, 11, 9, 0), 10.0, True),
        _met("SF-2", dt.datetime(2026, 11, 11, 9, 0), 24.0, False),
    ])

    report = carrier_report(clean, metrics, [{"code": "SWF", "name": "Swift"}], fake_rate)
    row = report.to_dict("records")[0]

    assert row["shipments"] == 1
    assert row["delivered"] == 1
    assert row["on_time_rate"] == 0.0
    assert row["avg_transit_hours"] == 24.0
    assert row["revenue_usd"] == 2.5
    assert calls == [(dt.date(2026, 11, 10), "UZS")]


def test_on_time_rate_ignores_none_and_rounding():
    clean = pd.DataFrame([
        _ship("SF-1", "SWF", "10.00"),
        _ship("SF-2", "SWF", "20.00"),
        _ship("SF-3", "SWF", "30.00"),
        _ship("SF-4", "SWF", "40.00"),  # delivered, no promised_date -> on_time=None
    ])
    metrics = pd.DataFrame([
        _met("SF-1", dt.datetime(2026, 11, 11, 9, 0), 10.0, True),
        _met("SF-2", dt.datetime(2026, 11, 11, 9, 0), 11.0, False),
        _met("SF-3", dt.datetime(2026, 11, 11, 9, 0), 13.0, False),
        _met("SF-4", dt.datetime(2026, 11, 11, 9, 0), 14.0, None),
    ])

    report = carrier_report(clean, metrics, [{"code": "SWF", "name": "Swift"}], lambda d, c: 1.0)
    row = report.to_dict("records")[0]

    assert row["shipments"] == 4
    assert row["delivered"] == 4
    assert row["on_time_rate"] == 0.3333       # 1 / 3 (SF-4 excluded)
    assert row["avg_transit_hours"] == 12.0    # (10 + 11 + 13 + 14) / 4
    assert row["revenue_usd"] == 100.0


def test_undelivered_shipments_still_count_toward_shipments_and_revenue():
    clean = pd.DataFrame([
        _ship("SF-1", "SWF", "100.00", currency="USD"),
        _ship("SF-2", "SWF", "50000.00", currency="UZS"),
    ])
    metrics = pd.DataFrame([
        _met("SF-1", None, None, None),
        _met("SF-2", None, None, None),
    ])

    def fake_rate(day, currency):
        return {"USD": 1.0, "UZS": 12500.0}[currency]

    report = carrier_report(clean, metrics, [{"code": "SWF", "name": "Swift"}], fake_rate)
    row = report.to_dict("records")[0]

    assert row["shipments"] == 2
    assert row["delivered"] == 0
    assert row["on_time_rate"] is None
    assert row["avg_transit_hours"] is None
    assert row["revenue_usd"] == 104.0


def test_multi_currency_and_date_passed_to_get_rate():
    calls = []

    def fake_rate(day, currency):
        calls.append((day, currency))
        return {
            (dt.date(2026, 11, 1), "UZS"): 12000.0,
            (dt.date(2026, 11, 2), "KZT"): 500.0,
            (dt.date(2026, 11, 3), "USD"): 1.0,
        }[(day, currency)]

    clean = pd.DataFrame([
        _ship("SF-1", "swf", "12000.00", currency=" uzs ", day=dt.datetime(2026, 11, 1, 23, 30)),
        _ship("SF-2", "SWF", "1000.00", currency="KZT", day=dt.datetime(2026, 11, 2, 0, 15)),
        _ship("SF-3", "SWF", "5.55", currency="USD", day=dt.datetime(2026, 11, 3, 12, 0)),
    ])
    metrics = pd.DataFrame(columns=["shipment_id", "delivered_at", "transit_hours", "on_time"])

    report = carrier_report(clean, metrics, [{"code": "SWF", "name": "Swift"}], fake_rate)
    row = report.to_dict("records")[0]

    assert row["revenue_usd"] == 8.55  # 1.00 + 2.00 + 5.55
    assert calls == [
        (dt.date(2026, 11, 1), "UZS"),
        (dt.date(2026, 11, 2), "KZT"),
        (dt.date(2026, 11, 3), "USD"),
    ]


def test_empty_clean_and_empty_metrics():
    clean = pd.DataFrame(columns=["shipment_id", "carrier_code", "created_at", "cost", "currency", "status"])
    metrics = pd.DataFrame(columns=["shipment_id", "delivered_at", "transit_hours", "on_time"])

    report = carrier_report(clean, metrics, CARRIERS, lambda d, c: 1.0)
    assert list(report.columns) == REPORT_COLUMNS
    assert report["carrier_code"].tolist() == ["AZN", "ORZ", "SWF"]
    assert all(
        r["shipments"] == 0 and r["revenue_usd"] == 0.0 and r["on_time_rate"] is None
        for r in report.to_dict("records")
    )


def test_avg_transit_hours_rounding():
    clean = pd.DataFrame([
        _ship("SF-1", "SWF", "1.00"),
        _ship("SF-2", "SWF", "1.00"),
        _ship("SF-3", "SWF", "1.00"),
    ])
    metrics = pd.DataFrame([
        _met("SF-1", dt.datetime(2026, 11, 11, 9, 0), 10.0, True),
        _met("SF-2", dt.datetime(2026, 11, 11, 9, 0), 10.0, True),
        _met("SF-3", dt.datetime(2026, 11, 11, 9, 0), 11.0, True),
    ])

    report = carrier_report(clean, metrics, [{"code": "SWF", "name": "Swift"}], lambda d, c: 1.0)
    row = report.to_dict("records")[0]
    assert row["avg_transit_hours"] == 10.33