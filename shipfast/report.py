"""T8: carrier report."""
from __future__ import annotations

import datetime as dt

import pandas as pd

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def _is_missing(value) -> bool:
    return value is None or bool(pd.isna(value))


def _to_date(value) -> dt.date:
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    raise ValueError(f"Expected date/datetime, got {type(value).__name__}: {value!r}")


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    """T8. One row per carrier in carriers.json, sorted by carrier_code. get_rate(date, currency) -> float."""
    metrics_by_id: dict[str, dict] = {}
    if not metrics.empty:
        for m in metrics.to_dict("records"):
            metrics_by_id[str(m["shipment_id"])] = m

    buckets: dict[str, dict] = {}
    for c in carriers:
        code = str(c["code"]).strip().upper()
        buckets[code] = {
            "carrier_code": code,
            "carrier_name": str(c["name"]),
            "shipments": 0,
            "delivered": 0,
            "on_time_yes": 0,
            "on_time_total": 0,
            "transit_sum": 0.0,
            "transit_count": 0,
            "revenue_usd": 0.0,
        }

    if not clean.empty:
        for rec in clean.to_dict("records"):
            if rec.get("status") == "cancelled":
                continue

            code = str(rec["carrier_code"]).strip().upper()
            b = buckets.get(code)
            if b is None:
                continue

            b["shipments"] += 1
            created_date = _to_date(rec["created_at"])
            currency = str(rec["currency"]).strip().upper()
            cost = float(rec["cost"])
            rate = float(get_rate(created_date, currency))
            b["revenue_usd"] += cost / rate

            m = metrics_by_id.get(str(rec["shipment_id"]))
            if m is None:
                continue

            if not _is_missing(m.get("delivered_at")):
                b["delivered"] += 1
                hours = m.get("transit_hours")
                if hours is not None and not _is_missing(hours):
                    b["transit_sum"] += float(hours)
                    b["transit_count"] += 1

            on_time = m.get("on_time")
            if not _is_missing(on_time):
                b["on_time_total"] += 1
                if bool(on_time):
                    b["on_time_yes"] += 1

    rows: list[dict] = []
    for code in sorted(buckets):
        b = buckets[code]
        on_time_rate = round(b["on_time_yes"] / b["on_time_total"], 4) if b["on_time_total"] > 0 else None
        avg_transit = round(b["transit_sum"] / b["transit_count"], 2) if b["transit_count"] > 0 else None
        rows.append(
            {
                "carrier_code": b["carrier_code"],
                "carrier_name": b["carrier_name"],
                "shipments": b["shipments"],
                "delivered": b["delivered"],
                "on_time_rate": on_time_rate,
                "avg_transit_hours": avg_transit,
                "revenue_usd": round(b["revenue_usd"], 2),
            }
        )

    report = pd.DataFrame(rows, columns=REPORT_COLUMNS)
    for col in ("on_time_rate", "avg_transit_hours"):
        report[col] = pd.Series([r[col] for r in rows], dtype="object")
    return report