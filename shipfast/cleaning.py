"""T4: shipment cleaning."""
from __future__ import annotations

import json
import pathlib
import datetime as dt
import math

import pandas as pd

from .parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight  # noqa: F401

CLEAN_COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
                 "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]
REJECT_COLUMNS = ["row", "shipment_id", "reason"]
VALID_STATUSES = {"created", "in_transit", "delivered", "cancelled", "lost"}

def load_reference(data_dir) -> tuple[list[dict], dict]:
    """Given: returns (carriers, cities) from carriers.json and cities.json."""
    d = pathlib.Path(data_dir)
    carriers = json.loads((d / "carriers.json").read_text(encoding="utf-8"))["carriers"]
    cities = json.loads((d / "cities.json").read_text(encoding="utf-8"))
    return carriers, cities


def read_shipments(path) -> pd.DataFrame:
    """Given: every column as a string, empty cells as "" (not NaN)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")

def _cell(rec: dict, key: str) -> str:
    val = rec.get(key, "")
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return ""
    return str(val)

def _normalize_status(value: str) -> str:
    status = value.strip().lower().replace("-", "_").replace(" ", "_")
    if status == "canceled":
        return "cancelled"
    return status


def _build_city_lookup(cities: dict) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical, aliases in cities.items():
        lookup[canonical.strip().casefold()] = canonical
        for alias in aliases:
            lookup[alias.strip().casefold()] = canonical
    return lookup

def clean_shipments(raw: pd.DataFrame, carriers: list[dict], cities: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T4. Returns (clean, rejects). See TASKS.md for the exact rules, columns and order."""
    valid_carriers = {c["code"].strip().upper() for c in carriers}
    city_lookup = _build_city_lookup(cities)

    reject_rows: list[dict] = []
    latest_by_id: dict[str, tuple[int, dt.datetime, dict]] = {}

    # Step 1 (MISSING_ID) and Step 2 (keep latest updated_at; later row wins ties)
    for row_num, rec in enumerate(raw.to_dict("records"), start=1):
        sid = _cell(rec, "shipment_id").strip()
        if not sid:
            reject_rows.append({"row": row_num, "shipment_id": "", "reason": "MISSING_ID"})
            continue

        updated_at = parse_datetime(_cell(rec, "updated_at"))
        if updated_at is None:
            raise ValueError(f"Row {row_num} ({sid}) has empty updated_at")

        existing = latest_by_id.get(sid)
        if existing is None or updated_at >= existing[1]:
            latest_by_id[sid] = (row_num, updated_at, rec)

    # Step 3: validate each kept row in strict priority order
    clean_rows: list[dict] = []
    for sid, (row_num, updated_at, rec) in latest_by_id.items():
        # 1. BAD_DATE
        try:
            created_at = parse_datetime(_cell(rec, "created_at"))
            promised_date = parse_date(_cell(rec, "promised_date"))
        except ValueError:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_DATE"})
            continue
        if created_at is None:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_DATE"})
            continue

        # 2. BAD_WEIGHT
        try:
            weight_kg = parse_weight(_cell(rec, "weight_kg"))
        except ValueError:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_WEIGHT"})
            continue
        if weight_kg is None or weight_kg <= 0:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_WEIGHT"})
            continue

        # 3. BAD_COST
        try:
            cost = parse_amount(_cell(rec, "cost"))
        except ValueError:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_COST"})
            continue
        if cost is None or cost <= 0:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_COST"})
            continue

        # 4. UNKNOWN_CARRIER
        carrier_code = _cell(rec, "carrier_code").strip().upper()
        if carrier_code not in valid_carriers:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "UNKNOWN_CARRIER"})
            continue

        # 5. UNKNOWN_CITY
        origin_city = city_lookup.get(_cell(rec, "origin_city").strip().casefold())
        dest_city = city_lookup.get(_cell(rec, "dest_city").strip().casefold())
        if origin_city is None or dest_city is None:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "UNKNOWN_CITY"})
            continue

        # 6. BAD_STATUS
        status = _normalize_status(_cell(rec, "status"))
        if status not in VALID_STATUSES:
            reject_rows.append({"row": row_num, "shipment_id": sid, "reason": "BAD_STATUS"})
            continue

        clean_rows.append(
            {
                "shipment_id": sid,
                "customer_phone": normalize_phone(_cell(rec, "customer_phone")),
                "carrier_code": carrier_code,
                "origin_city": origin_city,
                "dest_city": dest_city,
                "created_at": created_at,
                "promised_date": promised_date,
                "weight_kg": weight_kg,
                "cost": cost,
                "currency": _cell(rec, "currency").strip().upper(),
                "status": status,
                "updated_at": updated_at,
            }
        )

    clean_rows.sort(key=lambda r: r["shipment_id"])
    clean = pd.DataFrame(clean_rows, columns=CLEAN_COLUMNS)
    for col in ("customer_phone", "promised_date", "cost"):
        clean[col] = pd.Series([r[col] for r in clean_rows], dtype="object")

    reject_rows.sort(key=lambda r: r["row"])
    rejects = pd.DataFrame(reject_rows, columns=REJECT_COLUMNS)
    if rejects.empty:
        rejects["row"] = rejects["row"].astype("int64")

    return clean, rejects