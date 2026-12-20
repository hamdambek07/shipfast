import datetime as dt

import pandas as pd

from shipfast.events import METRICS_COLUMNS, delivery_metrics


def _clean_row(shipment_id, created_at, promised_date: dt.date | None = dt.date(2026, 11, 15), status="in_transit"):
    return {
        "shipment_id": shipment_id,
        "created_at": created_at,
        "promised_date": promised_date,
        "status": status,
    }


def _event_row(event_id, shipment_id, event_type, ts):
    return {
        "event_id": event_id,
        "shipment_id": shipment_id,
        "type": event_type,
        "ts": ts,
    }


def test_earliest_delivered_and_ignores_other_event_types():
    clean = pd.DataFrame([_clean_row("SF-1", dt.datetime(2026, 11, 10, 10, 0))])
    events = pd.DataFrame([
        _event_row("E1", "SF-1", "picked_up", dt.datetime(2026, 11, 10, 11, 0)),
        _event_row("E2", "SF-1", "out_for_delivery", dt.datetime(2026, 11, 11, 8, 0)),
        _event_row("E3", "SF-1", "delivered", dt.datetime(2026, 11, 12, 12, 0)),
        _event_row("E4", "SF-1", "delivered", dt.datetime(2026, 11, 11, 10, 0)),  # earliest
    ])

    m = delivery_metrics(clean, events)
    assert list(m.columns) == METRICS_COLUMNS
    assert m.loc[0, "delivered_at"] == dt.datetime(2026, 11, 11, 10, 0)
    assert m.loc[0, "transit_hours"] == 24.0
    assert m.loc[0, "on_time"] is True


def test_ignores_delivered_before_created_and_allows_equal():
    clean = pd.DataFrame([
        _clean_row("SF-1", dt.datetime(2026, 11, 10, 10, 0)),
        _clean_row("SF-2", dt.datetime(2026, 11, 10, 10, 0)),
        _clean_row("SF-3", dt.datetime(2026, 11, 10, 10, 0)),
    ])
    events = pd.DataFrame([
        # SF-1: only pre-creation event -> ignored (not delivered)
        _event_row("E1", "SF-1", "delivered", dt.datetime(2026, 11, 10, 9, 59, 59)),
        # SF-2: one before creation (ignored) + one valid after creation
        _event_row("E2", "SF-2", "delivered", dt.datetime(2026, 11, 9, 10, 0)),
        _event_row("E3", "SF-2", "delivered", dt.datetime(2026, 11, 11, 10, 0)),
        # SF-3: exact equality ts == created_at -> valid, 0.0 hours
        _event_row("E4", "SF-3", "delivered", dt.datetime(2026, 11, 10, 10, 0)),
    ])

    m = delivery_metrics(clean, events).set_index("shipment_id")
    assert m.loc["SF-1", "delivered_at"] is None
    assert m.loc["SF-1", "transit_hours"] is None
    assert m.loc["SF-1", "on_time"] is None

    assert m.loc["SF-2", "delivered_at"] == dt.datetime(2026, 11, 11, 10, 0)
    assert m.loc["SF-2", "transit_hours"] == 24.0
    assert m.loc["SF-2", "on_time"] is True

    assert m.loc["SF-3", "delivered_at"] == dt.datetime(2026, 11, 10, 10, 0)
    assert m.loc["SF-3", "transit_hours"] == 0.0
    assert m.loc["SF-3", "on_time"] is True


def test_cancelled_is_always_none_even_with_delivered_event():
    clean = pd.DataFrame([
        _clean_row("SF-C", dt.datetime(2026, 11, 10, 10, 0), dt.date(2026, 11, 15), status="cancelled"),
    ])
    events = pd.DataFrame([
        _event_row("E1", "SF-C", "delivered", dt.datetime(2026, 11, 11, 10, 0)),
    ])

    m = delivery_metrics(clean, events)
    assert m.loc[0, "delivered_at"] is None
    assert m.loc[0, "transit_hours"] is None
    assert m.loc[0, "on_time"] is None


def test_events_not_status_decide_delivery():
    clean = pd.DataFrame([
        _clean_row("SF-IN-TRANSIT", dt.datetime(2026, 11, 10, 10, 0), status="in_transit"),
        _clean_row("SF-DELIV-NO-EV", dt.datetime(2026, 11, 10, 10, 0), status="delivered"),
    ])
    events = pd.DataFrame([
        _event_row("E1", "SF-IN-TRANSIT", "delivered", dt.datetime(2026, 11, 11, 10, 0)),
    ])

    m = delivery_metrics(clean, events).set_index("shipment_id")
    assert m.loc["SF-IN-TRANSIT", "delivered_at"] == dt.datetime(2026, 11, 11, 10, 0)
    assert m.loc["SF-DELIV-NO-EV", "delivered_at"] is None
    assert m.loc["SF-DELIV-NO-EV", "on_time"] is None


def test_on_time_date_boundaries_and_missing_promised_date():
    clean = pd.DataFrame([
        _clean_row("SF-EQ", dt.datetime(2026, 11, 10, 10, 0), promised_date=dt.date(2026, 11, 15)),
        _clean_row("SF-LATE", dt.datetime(2026, 11, 10, 10, 0), promised_date=dt.date(2026, 11, 15)),
        _clean_row("SF-NOPROM", dt.datetime(2026, 11, 10, 10, 0), promised_date=None),
    ])
    events = pd.DataFrame([
        _event_row("E1", "SF-EQ", "delivered", dt.datetime(2026, 11, 15, 23, 59, 59)),
        _event_row("E2", "SF-LATE", "delivered", dt.datetime(2026, 11, 16, 0, 0, 0)),
        _event_row("E3", "SF-NOPROM", "delivered", dt.datetime(2026, 11, 12, 10, 0, 0)),
    ])

    m = delivery_metrics(clean, events).set_index("shipment_id")
    assert m.loc["SF-EQ", "on_time"] is True
    assert m.loc["SF-LATE", "on_time"] is False
    assert m.loc["SF-NOPROM", "delivered_at"] == dt.datetime(2026, 11, 12, 10, 0, 0)
    assert m.loc["SF-NOPROM", "transit_hours"] == 48.0
    assert m.loc["SF-NOPROM", "on_time"] is None


def test_transit_hours_rounding_and_naive_datetime():
    clean = pd.DataFrame([_clean_row("SF-1", dt.datetime(2026, 11, 10, 10, 0))])
    events = pd.DataFrame([
        _event_row("E1", "SF-1", "delivered", dt.datetime(2026, 11, 10, 10, 20)),  # 1/3 hour -> 0.33
    ])

    m = delivery_metrics(clean, events)
    delivered_at = m.loc[0, "delivered_at"]
    assert isinstance(delivered_at, dt.datetime)
    assert delivered_at.tzinfo is None
    assert m.loc[0, "transit_hours"] == 0.33


def test_ignores_orphan_events_and_sorts_by_shipment_id():
    clean = pd.DataFrame([
        _clean_row("SF-020", dt.datetime(2026, 11, 10, 10, 0)),
        _clean_row("SF-010", dt.datetime(2026, 11, 10, 10, 0)),
    ])
    events = pd.DataFrame([
        _event_row("E1", "SF-999", "delivered", dt.datetime(2026, 11, 11, 10, 0)),
    ])

    m = delivery_metrics(clean, events)
    assert m["shipment_id"].tolist() == ["SF-010", "SF-020"]


def test_empty_events_and_empty_clean():
    empty_events = pd.DataFrame(columns=["event_id", "shipment_id", "type", "ts"])
    clean = pd.DataFrame([_clean_row("SF-1", dt.datetime(2026, 11, 10, 10, 0))])

    m1 = delivery_metrics(clean, empty_events)
    assert len(m1) == 1
    assert m1.loc[0, "delivered_at"] is None

    empty_clean = pd.DataFrame(columns=["shipment_id", "created_at", "promised_date", "status"])
    m2 = delivery_metrics(empty_clean, empty_events)
    assert list(m2.columns) == METRICS_COLUMNS
    assert m2.empty