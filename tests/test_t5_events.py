import datetime as dt
import json

from shipfast.events import EVENT_COLUMNS, read_events


def test_read_events_valid_timezones_and_sorting(tmp_path):
    f = tmp_path / "2026-11-11.jsonl"
    lines = [
        json.dumps({"event_id": "E3", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-11T00:00:00Z"}),
        json.dumps({"event_id": "E1", "shipment_id": "SF-999", "type": "in_transit", "ts": "2026-11-11T03:00:00+03:00"}),
        json.dumps({"event_id": "E2", "shipment_id": "SF-1", "type": "picked_up", "ts": "2026-11-11T04:59:59+05:00"}),
    ]
    f.write_text("\n".join(lines), encoding="utf-8")

    events, stats = read_events(tmp_path)

    assert list(events.columns) == EVENT_COLUMNS
    # E2 is 04:59:59; E1 and E3 both convert to 05:00:00 so event_id breaks the tie
    assert events["event_id"].tolist() == ["E2", "E1", "E3"]
    ts0 = events.loc[0, "ts"]
    ts1 = events.loc[1, "ts"]
    assert isinstance(ts0, dt.datetime) and ts0.tzinfo is None
    assert ts0 == dt.datetime(2026, 11, 11, 4, 59, 59)
    assert ts1 == dt.datetime(2026, 11, 11, 5, 0, 0)
    assert stats == {"files": 1, "lines": 3, "bad_lines": 0, "duplicates": 0, "events": 3}


def test_read_events_skips_blanks_and_ignores_non_jsonl(tmp_path):
    (tmp_path / "notes.txt").write_text("ignore me\n", encoding="utf-8")
    (tmp_path / "other.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "events.jsonl").write_text(
        "\n   \n"
        + json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-11T05:00:00Z"})
        + "\n\t\n",
        encoding="utf-8",
    )

    events, stats = read_events(tmp_path)

    assert len(events) == 1
    assert stats == {"files": 1, "lines": 1, "bad_lines": 0, "duplicates": 0, "events": 1}


def test_read_events_counts_all_bad_line_kinds(tmp_path):
    f = tmp_path / "bad.jsonl"
    f.write_text(
        "\n".join([
            "{broken json",
            "[1, 2, 3]",
            json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "delivered"}),
            json.dumps({"event_id": "E2", "shipment_id": "   ", "type": "delivered", "ts": "2026-11-11T05:00:00Z"}),
            json.dumps({"event_id": "E3", "shipment_id": "SF-1", "type": "delivered", "ts": "not-a-date"}),
            json.dumps({"event_id": "E4", "shipment_id": "SF-1", "type": "delivered", "ts": None}),
            json.dumps({"event_id": "E5", "shipment_id": "SF-1", "type": "picked_up", "ts": "2026-11-11T05:00:00+05:00"}),
        ]),
        encoding="utf-8",
    )

    events, stats = read_events(tmp_path)

    assert events["event_id"].tolist() == ["E5"]
    assert stats == {"files": 1, "lines": 7, "bad_lines": 6, "duplicates": 0, "events": 1}


def test_read_events_dedup_across_files_keeps_first_in_filename_order(tmp_path):
    (tmp_path / "2026-11-02.jsonl").write_text(
        json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "delivered", "ts": "2026-11-02T10:00:00+05:00"}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "2026-11-01.jsonl").write_text(
        "\n".join([
            json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "picked_up", "ts": "2026-11-01T10:00:00+05:00"}),
            json.dumps({"event_id": "E2", "shipment_id": "SF-2", "type": "in_transit", "ts": "2026-11-01T11:00:00+05:00"}),
            json.dumps({"event_id": "E2", "shipment_id": "SF-2", "type": "out_for_delivery", "ts": "2026-11-01T12:00:00+05:00"}),
        ]),
        encoding="utf-8",
    )

    events, stats = read_events(tmp_path)

    assert events["event_id"].tolist() == ["E1", "E2"]
    assert events["type"].tolist() == ["picked_up", "in_transit"]
    assert stats == {"files": 2, "lines": 4, "bad_lines": 0, "duplicates": 2, "events": 2}


def test_read_events_bad_line_with_duplicate_id_counts_as_bad_not_duplicate(tmp_path):
    f = tmp_path / "dup_bad.jsonl"
    f.write_text(
        "\n".join([
            json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "picked_up", "ts": "2026-11-01T10:00:00Z"}),
            json.dumps({"event_id": "E1", "shipment_id": "SF-1", "type": "delivered", "ts": "invalid"}),
        ]),
        encoding="utf-8",
    )

    events, stats = read_events(tmp_path)

    assert len(events) == 1
    assert stats == {"files": 1, "lines": 2, "bad_lines": 1, "duplicates": 0, "events": 1}


def test_read_events_empty_folder(tmp_path):
    events, stats = read_events(tmp_path)

    assert list(events.columns) == EVENT_COLUMNS
    assert events.empty
    assert stats == {"files": 0, "lines": 0, "bad_lines": 0, "duplicates": 0, "events": 0}