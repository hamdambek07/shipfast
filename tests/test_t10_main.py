import csv
import json
import pathlib

import requests

import shipfast.main as main_mod


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.headers: dict[str, str] = {}
        self.text = ""

    def json(self) -> dict:
        return self._payload


def _build_sample_data(data_dir: pathlib.Path) -> None:
    events_dir = data_dir / "events"
    events_dir.mkdir(parents=True)

    (data_dir / "carriers.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-11-12T00:00:00+05:00",
                "carriers": [
                    {"code": "SWF", "name": "Swift", "active": True},
                    {"code": "ORZ", "name": "Orzu", "active": False},
                ],
            }
        ),
        encoding="utf-8",
    )
    (data_dir / "cities.json").write_text(
        json.dumps({"Tashkent": ["toshkent"], "Bukhara": ["buxoro"]}),
        encoding="utf-8",
    )
    (data_dir / "shipments.csv").write_text(
        "\n".join(
            [
                "shipment_id,customer_phone,carrier_code,origin_city,dest_city,created_at,promised_date,weight_kg,cost,currency,status,updated_at",
                "SF-1,+998 90 123 45 67,SWF,Tashkent,Bukhara,2026-11-10 10:00:00,2026-11-12,1.5,120000,UZS,in_transit,2026-11-10 10:00:00",
                "SF-2,invalid,SWF,toshkent,buxoro,2026-11-10 12:00:00,,500g,12.5,USD,created,2026-11-10 12:00:00",
                ",+998901234567,SWF,Tashkent,Bukhara,2026-11-10 10:00:00,2026-11-12,1,10,USD,created,2026-11-10 10:00:00",
                "SF-3,+998901234567,SWF,Tashkent,Bukhara,2026-11-10 10:00:00,2026-11-12,1,-5,USD,created,2026-11-10 10:00:00",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (events_dir / "2026-11-11.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "event_id": "E1",
                        "shipment_id": "SF-1",
                        "type": "delivered",
                        "ts": "2026-11-11T05:00:00Z",  # 2026-11-11 10:00:00 Tashkent (24.00h)
                    }
                ),
                "{bad json",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def _fake_api_get(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        assert params is not None
        if url.endswith("/rates"):
            return _FakeResponse(200, {"date": params["date"], "base": "USD", "rates": {"UZS": 12000.0}})
        if url.endswith("/customers"):
            page = params["page"]
            if page == 1:
                return _FakeResponse(200, {"items": [{"id": 1}, {"id": 2}], "page": 1, "next_page": 2})
            return _FakeResponse(200, {"items": [{"id": 3}], "page": 2, "next_page": None})
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(requests, "get", fake_get)
    return calls


def _read_csv(path: pathlib.Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def test_pipeline_writes_all_five_outputs_and_formats(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "nested" / "out"
    _build_sample_data(data_dir)
    calls = _fake_api_get(monkeypatch)

    load_calls: list[tuple[int, str]] = []
    monkeypatch.setattr(main_mod, "load_shipments", lambda clean, dsn: load_calls.append((len(clean), dsn)))

    rc = main_mod.main(
        ["--data", str(data_dir), "--out", str(out_dir), "--api-url", "http://fake", "--api-key", "secret"]
    )

    assert rc == 0
    assert load_calls == []
    assert all(c["headers"] == {"X-API-Key": "secret"} for c in calls)

    clean_rows = _read_csv(out_dir / "clean_shipments.csv")
    assert clean_rows == [
        [
            "shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city",
            "created_at", "promised_date", "weight_kg", "cost", "currency", "status", "updated_at",
        ],
        [
            "SF-1", "+998901234567", "SWF", "Tashkent", "Bukhara",
            "2026-11-10 10:00:00", "2026-11-12", "1.500", "120000.00", "UZS", "in_transit", "2026-11-10 10:00:00",
        ],
        [
            "SF-2", "", "SWF", "Tashkent", "Bukhara",
            "2026-11-10 12:00:00", "", "0.500", "12.50", "USD", "created", "2026-11-10 12:00:00",
        ],
    ]

    assert _read_csv(out_dir / "rejects.csv") == [
        ["row", "shipment_id", "reason"],
        ["3", "", "MISSING_ID"],
        ["4", "SF-3", "BAD_COST"],
    ]

    assert _read_csv(out_dir / "delivery_metrics.csv") == [
        ["shipment_id", "delivered_at", "transit_hours", "on_time"],
        ["SF-1", "2026-11-11 10:00:00", "24.00", "true"],
        ["SF-2", "", "", ""],
    ]

    assert _read_csv(out_dir / "carrier_report.csv") == [
        ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate", "avg_transit_hours", "revenue_usd"],
        ["ORZ", "Orzu", "0", "0", "", "", "0.00"],
        ["SWF", "Swift", "2", "1", "1.0000", "24.00", "22.50"],
    ]

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary == {
        "rows_read": 4,
        "clean": 2,
        "rejected": 2,
        "rejects_by_reason": {"BAD_COST": 1, "MISSING_ID": 1},
        "events": {"files": 1, "lines": 2, "bad_lines": 1, "duplicates": 0, "events": 1},
        "customers": 3,
    }


def test_pipeline_calls_load_shipments_when_dsn_given(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _build_sample_data(data_dir)
    _fake_api_get(monkeypatch)

    load_calls: list[tuple[int, str]] = []
    monkeypatch.setattr(main_mod, "load_shipments", lambda clean, dsn: load_calls.append((len(clean), dsn)))

    rc = main_mod.main(
        [
            "--data", str(data_dir),
            "--out", str(out_dir),
            "--api-url", "http://fake",
            "--api-key", "secret",
            "--dsn", "postgresql://test/db",
        ]
    )

    assert rc == 0
    assert load_calls == [(2, "postgresql://test/db")]