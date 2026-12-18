"""T5–T6: tracking events and delivery metrics."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import parse_datetime

EVENT_COLUMNS = ["event_id", "shipment_id", "type", "ts"]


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


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """T6. One row per clean shipment: shipment_id, delivered_at, transit_hours, on_time."""
    raise NotImplementedError
