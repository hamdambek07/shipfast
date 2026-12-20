"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import json
import pathlib
from collections import defaultdict
import datetime as dt

import pandas as pd

from .parsing import parse_datetime

EVENT_COLUMNS = ["event_id", "shipment_id", "type", "ts"]
METRICS_COLUMNS = ["shipment_id", "delivered_at", "transit_hours", "on_time"]


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    """T5. Read every *.jsonl file in folder -> (events DataFrame, stats dict)."""
    folder_path = pathlib.Path(folder)
    files = sorted(
        (p for p in folder_path.iterdir() if p.is_file() and p.suffix == ".jsonl"),
        key=lambda p: p.name,
    )

    lines = 0
    bad_lines = 0
    duplicates = 0
    seen_ids: set[str] = set()
    rows: list[dict] = []

    for file_path in files:
        with file_path.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                if not raw_line.strip():
                    continue

                lines += 1

                try:
                    obj = json.loads(raw_line)
                except json.JSONDecodeError:
                    bad_lines += 1
                    continue

                if not isinstance(obj, dict):
                    bad_lines += 1
                    continue

                # All 4 required fields must exist, be strings, and be non-empty after trimming
                event_id = obj.get("event_id")
                shipment_id = obj.get("shipment_id")
                event_type = obj.get("type")
                raw_ts = obj.get("ts")

                if (
                    not isinstance(event_id, str)
                    or not isinstance(shipment_id, str)
                    or not isinstance(event_type, str)
                    or not isinstance(raw_ts, str)
                ):
                    bad_lines += 1
                    continue

                event_id = event_id.strip()
                shipment_id = shipment_id.strip()
                event_type = event_type.strip()
                if not event_id or not shipment_id or not event_type or not raw_ts.strip():
                    bad_lines += 1
                    continue

                try:
                    ts = parse_datetime(raw_ts)
                except ValueError:
                    bad_lines += 1
                    continue
                if ts is None:
                    bad_lines += 1
                    continue

                if event_id in seen_ids:
                    duplicates += 1
                    continue

                seen_ids.add(event_id)
                rows.append(
                    {
                        "event_id": event_id,
                        "shipment_id": shipment_id,
                        "type": event_type,
                        "ts": ts,
                    }
                )

    rows.sort(key=lambda r: (r["ts"], r["event_id"]))
    events = pd.DataFrame(rows, columns=EVENT_COLUMNS)

    stats = {
        "files": len(files),
        "lines": lines,
        "bad_lines": bad_lines,
        "duplicates": duplicates,
        "events": len(rows),
    }
    return events, stats


def _to_datetime(value) -> dt.datetime:
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, dt.datetime):
        return value
    raise ValueError(f"Expected datetime, got {type(value).__name__}: {value!r}")


def _to_date(value) -> dt.date | None:
    if value is None or bool(pd.isna(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return None


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    delivered_ts_by_id: dict[str, list[dt.datetime]] = defaultdict(list)
    if not events.empty:
        for ev in events.to_dict("records"):
            if ev.get("type") != "delivered":
                continue
            sid = str(ev["shipment_id"])
            delivered_ts_by_id[sid].append(_to_datetime(ev["ts"]))

    rows: list[dict] = []
    for rec in clean.to_dict("records"):
        sid = str(rec["shipment_id"])
        status = rec.get("status")
        created_at = _to_datetime(rec["created_at"])
        promised_date = _to_date(rec.get("promised_date"))

        delivered_at: dt.datetime | None = None
        transit_hours: float | None = None
        on_time: bool | None = None

        if status != "cancelled":
            candidates = [ts for ts in delivered_ts_by_id.get(sid, ()) if ts >= created_at]
            if candidates:
                delivered_at = min(candidates)
                hours = (delivered_at - created_at).total_seconds() / 3600.0
                transit_hours = round(hours, 2)
                if promised_date is not None:
                    on_time = delivered_at.date() <= promised_date

        rows.append(
            {
                "shipment_id": sid,
                "delivered_at": delivered_at,
                "transit_hours": transit_hours,
                "on_time": on_time,
            }
        )

    rows.sort(key=lambda r: r["shipment_id"])
    metrics = pd.DataFrame(rows, columns=METRICS_COLUMNS)
    for col in ("delivered_at", "transit_hours", "on_time"):
        metrics[col] = pd.Series([r[col] for r in rows], dtype="object")
    return metrics
