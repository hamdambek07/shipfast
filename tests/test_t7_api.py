import datetime as dt

import pytest
import requests

from shipfast.api import ApiClient, ApiError


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload=None,
        headers: dict[str, str] | None = None,
        text: str = "",
    ):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


def _install_fake_get(monkeypatch, outcomes):
    calls: list[dict] = []
    queue = list(outcomes)

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(requests, "get", fake_get)
    return calls


def test_get_json_success_sends_header_params_and_timeout(monkeypatch):
    calls = _install_fake_get(monkeypatch, [_FakeResponse(200, {"ok": True})])
    sleeps: list[float] = []
    client = ApiClient("http://test/", "secret-key", timeout=3.5, sleep=sleeps.append)

    data = client.get_json("/rates", params={"date": "2026-11-03"})

    assert data == {"ok": True}
    assert sleeps == []
    assert calls == [
        {
            "url": "http://test/rates",
            "headers": {"X-API-Key": "secret-key"},
            "params": {"date": "2026-11-03"},
            "timeout": 3.5,
        }
    ]


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_get_json_retries_on_retryable_status_with_backoff(monkeypatch, status):
    calls = _install_fake_get(
        monkeypatch,
        [
            _FakeResponse(status, text="temp"),
            _FakeResponse(status, text="temp"),
            _FakeResponse(200, {"ok": True}),
        ],
    )
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", max_retries=4, backoff=0.5, sleep=sleeps.append)

    assert client.get_json("/ping") == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_get_json_uses_retry_after_header(monkeypatch):
    calls = _install_fake_get(
        monkeypatch,
        [
            _FakeResponse(429, headers={"Retry-After": "3"}, text="slow down"),
            _FakeResponse(429, headers={"retry-after": "0"}, text="slow down"),
            _FakeResponse(200, {"ok": True}),
        ],
    )
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", backoff=0.5, sleep=sleeps.append)

    assert client.get_json("/ping") == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [3.0, 0.0]


def test_get_json_retries_on_timeout_and_connection_error(monkeypatch):
    calls = _install_fake_get(
        monkeypatch,
        [
            requests.Timeout("too slow"),
            requests.ConnectionError("refused"),
            _FakeResponse(200, {"ok": True}),
        ],
    )
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", backoff=0.5, sleep=sleeps.append)

    assert client.get_json("/ping") == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_get_json_exhausts_retries_http_status(monkeypatch):
    calls = _install_fake_get(
        monkeypatch,
        [
            _FakeResponse(503, text="down"),
            _FakeResponse(503, text="down"),
            _FakeResponse(503, text="down"),
        ],
    )
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", max_retries=2, backoff=0.5, sleep=sleeps.append)

    with pytest.raises(ApiError) as exc_info:
        client.get_json("/ping")

    assert exc_info.value.status == 503
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_get_json_exhausts_retries_network_error(monkeypatch):
    calls = _install_fake_get(
        monkeypatch,
        [
            requests.Timeout("t1"),
            requests.ConnectionError("c1"),
            requests.Timeout("t2"),
        ],
    )
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", max_retries=2, backoff=0.5, sleep=sleeps.append)

    with pytest.raises(ApiError) as exc_info:
        client.get_json("/ping")

    assert exc_info.value.status is None
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_get_json_non_retryable_status_fails_immediately(monkeypatch, status):
    calls = _install_fake_get(monkeypatch, [_FakeResponse(status, text="nope")])
    sleeps: list[float] = []
    client = ApiClient("http://test", "k", max_retries=4, sleep=sleeps.append)

    with pytest.raises(ApiError) as exc_info:
        client.get_json("/ping")

    assert exc_info.value.status == status
    assert len(calls) == 1
    assert sleeps == []


def test_get_rates_404_fallback_and_cache(monkeypatch):
    day = dt.date(2026, 11, 10)
    calls = _install_fake_get(
        monkeypatch,
        [
            _FakeResponse(404, text="missing"),
            _FakeResponse(404, text="missing"),
            _FakeResponse(200, {"rates": {"UZS": 12800.0}}),
        ],
    )
    client = ApiClient("http://test", "k", sleep=lambda _: None)

    assert client.get_rates(day) == {"UZS": 12800.0}
    assert len(calls) == 3
    assert [c["params"]["date"] for c in calls] == ["2026-11-10", "2026-11-09", "2026-11-08"]

    # Repeated lookup for requested day and found day must hit cache (0 new requests)
    assert client.get_rates(day) == {"UZS": 12800.0}
    assert client.get_rates(dt.date(2026, 11, 8)) == {"UZS": 12800.0}
    assert len(calls) == 3


def test_get_rates_exhausts_7_day_fallback(monkeypatch):
    day = dt.date(2026, 11, 10)
    calls = _install_fake_get(monkeypatch, [_FakeResponse(404, text="missing") for _ in range(8)])
    client = ApiClient("http://test", "k", sleep=lambda _: None)

    with pytest.raises(ApiError) as exc_info:
        client.get_rates(day)

    assert exc_info.value.status == 404
    assert len(calls) == 8
    assert calls[0]["params"] == {"date": "2026-11-10"}
    assert calls[-1]["params"] == {"date": "2026-11-03"}


def test_get_rates_does_not_fallback_on_non_404(monkeypatch):
    calls = _install_fake_get(monkeypatch, [_FakeResponse(401, text="bad key")])
    client = ApiClient("http://test", "k", sleep=lambda _: None)

    with pytest.raises(ApiError) as exc_info:
        client.get_rates(dt.date(2026, 11, 10))

    assert exc_info.value.status == 401
    assert len(calls) == 1


def test_get_rate_usd_shortcut_and_currency_lookup(monkeypatch):
    day = dt.date(2026, 11, 10)
    calls = _install_fake_get(
        monkeypatch,
        [_FakeResponse(200, {"rates": {"UZS": 12791, "KZT": 512.9}})],
    )
    client = ApiClient("http://test", "k", sleep=lambda _: None)

    assert client.get_rate(day, "usd") == 1.0
    assert client.get_rate(day, " USD ") == 1.0
    assert len(calls) == 0

    uzs = client.get_rate(day, " uzs ")
    assert uzs == 12791.0
    assert isinstance(uzs, float)
    assert len(calls) == 1


def test_get_all_customers_pagination(monkeypatch):
    calls = _install_fake_get(
        monkeypatch,
        [
            _FakeResponse(200, {"items": [{"id": 1}, {"id": 2}], "page": 1, "next_page": 2}),
            _FakeResponse(200, {"items": [{"id": 3}], "page": 2, "next_page": 3}),
            _FakeResponse(200, {"items": [{"id": 4}], "page": 3, "next_page": None}),
        ],
    )
    client = ApiClient("http://test", "k", sleep=lambda _: None)

    assert client.get_all_customers() == [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}]
    assert [c["params"] for c in calls] == [{"page": 1}, {"page": 2}, {"page": 3}]