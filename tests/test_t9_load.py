import datetime as dt
from decimal import Decimal

import pandas as pd
import psycopg

from shipfast.load import DDL, UPSERT_SQL, load_shipments


class _FakeCursor:
    def __init__(self, state: dict):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str):
        self.state["executed"].append(sql)

    def executemany(self, sql: str, params):
        rows = list(params)
        self.state["executemany"].append((sql, rows))
        norm = " ".join(sql.split()).lower()
        assert "on conflict (shipment_id) do update" in norm
        assert "where excluded.updated_at > shipfast.shipments.updated_at" in norm
        for row in rows:
            sid = row[0]
            updated_at = row[11]
            existing = self.state["table"].get(sid)
            if existing is None or updated_at > existing[11]:
                self.state["table"][sid] = row


class _FakeConn:
    def __init__(self, state: dict):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.state["committed"] = exc_type is None
        return False

    def cursor(self):
        return _FakeCursor(self.state)


def _make_state() -> dict:
    return {"dsn": None, "executed": [], "executemany": [], "table": {}, "committed": False}


def _row(
    sid: str = "SF-001",
    phone: str | float | None = "+998901234567",
    promised: dt.date | pd.Timestamp | None = dt.date(2026, 11, 15),
    status: str = "in_transit",
    updated_at: dt.datetime | pd.Timestamp = dt.datetime(2026, 11, 11, 10, 0),
    weight: float = 1.5,
    cost: Decimal | float = Decimal("100.50"),
):
    return {
        "shipment_id": sid,
        "customer_phone": phone,
        "carrier_code": "SWF",
        "origin_city": "Tashkent",
        "dest_city": "Bukhara",
        "created_at": pd.Timestamp("2026-11-10 09:00:00"),
        "promised_date": promised,
        "weight_kg": weight,
        "cost": cost,
        "currency": "USD",
        "status": status,
        "updated_at": updated_at,
    }


def test_runs_ddl_and_converts_types(monkeypatch):
    state = _make_state()

    def fake_connect(dsn: str):
        state["dsn"] = dsn
        return _FakeConn(state)

    monkeypatch.setattr(psycopg, "connect", fake_connect)

    df = pd.DataFrame([
        _row("SF-001", phone=None, promised=None, cost=Decimal("12.34"), weight=1.25),
        _row("SF-002", phone=float("nan"), promised=pd.Timestamp("2026-11-20"), cost=50.5, weight=2.0),
    ])
    load_shipments(df, "postgresql://u:p@localhost:5433/db")

    assert state["dsn"] == "postgresql://u:p@localhost:5433/db"
    assert state["committed"] is True
    assert state["executed"] == [DDL]
    assert len(state["table"]) == 2

    r1 = state["table"]["SF-001"]
    assert r1[1] is None and r1[6] is None
    assert type(r1[5]) is dt.datetime and type(r1[11]) is dt.datetime
    assert r1[7] == Decimal("1.25") and r1[8] == Decimal("12.34")

    r2 = state["table"]["SF-002"]
    assert r2[1] is None and r2[6] == dt.date(2026, 11, 20)
    assert r2[8] == Decimal("50.5")


def test_upsert_idempotent_older_ignored_newer_wins(monkeypatch):
    state = _make_state()
    monkeypatch.setattr(psycopg, "connect", lambda dsn: _FakeConn(state))

    # Initial insert
    load_shipments(pd.DataFrame([_row("SF-001", status="created", updated_at=dt.datetime(2026, 11, 11, 10, 0))]), "dsn")
    # Same updated_at -> no change
    load_shipments(pd.DataFrame([_row("SF-001", status="delivered", updated_at=dt.datetime(2026, 11, 11, 10, 0))]), "dsn")
    assert state["table"]["SF-001"][10] == "created"
    # Older updated_at -> ignored
    load_shipments(pd.DataFrame([_row("SF-001", status="lost", updated_at=dt.datetime(2026, 11, 11, 9, 59))]), "dsn")
    assert state["table"]["SF-001"][10] == "created"
    # Newer updated_at -> updated
    load_shipments(pd.DataFrame([_row("SF-001", status="delivered", updated_at=dt.datetime(2026, 11, 11, 10, 1))]), "dsn")
    assert state["table"]["SF-001"][10] == "delivered"
    assert len(state["table"]) == 1


def test_empty_dataframe_runs_ddl_only(monkeypatch):
    state = _make_state()
    monkeypatch.setattr(psycopg, "connect", lambda dsn: _FakeConn(state))

    empty = pd.DataFrame(columns=list(_row().keys()))
    load_shipments(empty, "dsn")

    assert state["executed"] == [DDL]
    assert state["executemany"] == []


def test_upsert_sql_placeholder_count():
    assert UPSERT_SQL.count("%s") == 12