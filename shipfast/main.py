"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import datetime as dt
from decimal import Decimal
import json
import pathlib
import sys

import pandas as pd

from .api import ApiClient
from .cleaning import CLEAN_COLUMNS, clean_shipments, load_reference, read_shipments
from .events import delivery_metrics, read_events
from .load import load_shipments
from .report import REPORT_COLUMNS, carrier_report


def _is_missing(value) -> bool:
    return value is None or bool(pd.isna(value))


def _fmt_dt(value) -> str:
    if _is_missing(value):
        return ""
    if isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _fmt_date(value) -> str:
    if _is_missing(value):
        return ""
    if isinstance(value, (pd.Timestamp, dt.datetime)):
        return value.date().strftime("%Y-%m-%d")
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _fmt_num(value, decimals: int) -> str:
    if _is_missing(value):
        return ""
    if isinstance(value, Decimal):
        return f"{value:.{decimals}f}"
    return f"{float(value):.{decimals}f}"


def _fmt_bool(value) -> str:
    if _is_missing(value):
        return ""
    return "true" if bool(value) else "false"


def _fmt_str(value) -> str:
    if _is_missing(value):
        return ""
    return str(value)


def _write_csv(path: pathlib.Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)

    data_dir = pathlib.Path(a.data)
    out_dir = pathlib.Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Reference data + shipment cleaning (T4)
    carriers, cities = load_reference(data_dir)
    raw = read_shipments(data_dir / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    # 2. Events + delivery metrics (T5, T6)
    events, event_stats = read_events(data_dir / "events")
    metrics = delivery_metrics(clean, events)

    # 3-4. Partner API: carrier report + customers (T7, T8)
    client = ApiClient(a.api_url, a.api_key)
    report = carrier_report(clean, metrics, carriers, client.get_rate)
    customers = client.get_all_customers()

    # 5. Optional PostgreSQL load (T9)
    if a.dsn:
        load_shipments(clean, a.dsn)

    # Write the 5 output files
    clean_rows = [
        [
            _fmt_str(r["shipment_id"]),
            _fmt_str(r["customer_phone"]),
            _fmt_str(r["carrier_code"]),
            _fmt_str(r["origin_city"]),
            _fmt_str(r["dest_city"]),
            _fmt_dt(r["created_at"]),
            _fmt_date(r["promised_date"]),
            _fmt_num(r["weight_kg"], 3),
            _fmt_num(r["cost"], 2),
            _fmt_str(r["currency"]),
            _fmt_str(r["status"]),
            _fmt_dt(r["updated_at"]),
        ]
        for r in clean.to_dict("records")
    ]
    _write_csv(out_dir / "clean_shipments.csv", CLEAN_COLUMNS, clean_rows)

    reject_rows = [
        [str(int(r["row"])), _fmt_str(r["shipment_id"]), _fmt_str(r["reason"])]
        for r in rejects.to_dict("records")
    ]
    _write_csv(out_dir / "rejects.csv", ["row", "shipment_id", "reason"], reject_rows)

    metrics_rows = [
        [
            _fmt_str(r["shipment_id"]),
            _fmt_dt(r["delivered_at"]),
            _fmt_num(r["transit_hours"], 2),
            _fmt_bool(r["on_time"]),
        ]
        for r in metrics.to_dict("records")
    ]
    _write_csv(
        out_dir / "delivery_metrics.csv",
        ["shipment_id", "delivered_at", "transit_hours", "on_time"],
        metrics_rows,
    )

    report_rows = [
        [
            _fmt_str(r["carrier_code"]),
            _fmt_str(r["carrier_name"]),
            str(int(r["shipments"])),
            str(int(r["delivered"])),
            _fmt_num(r["on_time_rate"], 4),
            _fmt_num(r["avg_transit_hours"], 2),
            _fmt_num(r["revenue_usd"], 2),
        ]
        for r in report.to_dict("records")
    ]
    _write_csv(out_dir / "carrier_report.csv", REPORT_COLUMNS, report_rows)

    reason_counts = Counter(str(x) for x in rejects["reason"].tolist()) if not rejects.empty else Counter()
    summary = {
        "rows_read": len(raw),
        "clean": len(clean),
        "rejected": len(rejects),
        "rejects_by_reason": {k: int(v) for k, v in sorted(reason_counts.items())},
        "events": event_stats,
        "customers": len(customers),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())