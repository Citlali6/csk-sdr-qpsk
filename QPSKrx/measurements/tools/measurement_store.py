"""SQLite storage and file metrics for SDR measurement records."""

from __future__ import annotations

import csv
import os
import sqlite3
import time
import zlib
from contextlib import closing
from datetime import datetime


BASE_COLUMNS = [
    ("id", "INTEGER PRIMARY KEY AUTOINCREMENT"),
    ("created_at", "TEXT NOT NULL"),
    ("source_file", "TEXT NOT NULL"),
    ("output_file", "TEXT NOT NULL"),
    ("center_freq_hz", "REAL"),
    ("sample_rate", "REAL"),
    ("tx_gain", "REAL"),
    ("rx_gain", "REAL"),
    ("input_size_bytes", "INTEGER"),
    ("output_size_bytes", "INTEGER"),
    ("started_at", "TEXT"),
    ("finished_at", "TEXT"),
    ("duration_seconds", "REAL"),
    ("throughput_bytes_per_second", "REAL"),
    ("source_crc32", "TEXT"),
    ("output_crc32", "TEXT"),
    ("crc_match", "INTEGER"),
    ("status", "TEXT NOT NULL"),
    ("distance_m", "REAL"),
    ("antenna_name", "TEXT"),
    ("scenario", "TEXT"),
    ("notes", "TEXT"),
]


EXTENDED_COLUMNS = [
    ("spectrum_screenshot", "TEXT"),
    ("constellation_raw_screenshot", "TEXT"),
    ("constellation_timing_screenshot", "TEXT"),
    ("constellation_equalizer_screenshot", "TEXT"),
    ("constellation_costas_screenshot", "TEXT"),
    ("constellation_quality", "TEXT"),
    ("spectrum_notes", "TEXT"),
    ("diff_bytes", "INTEGER"),
    ("byte_error_rate", "REAL"),
    ("bit_error_rate_proxy", "REAL"),
    ("first_diff_offset", "INTEGER"),
    ("last_diff_offset", "INTEGER"),
    ("diff_span_bytes", "INTEGER"),
    ("diff_region", "TEXT"),
    ("diff_region_detail", "TEXT"),
    ("diff_head_bytes", "INTEGER"),
    ("diff_middle_bytes", "INTEGER"),
    ("diff_tail_bytes", "INTEGER"),
    ("decoded_frame_count", "INTEGER"),
    ("missing_frame_count", "INTEGER"),
    ("duplicate_frame_count", "INTEGER"),
    ("max_consecutive_missing_frames", "INTEGER"),
    ("per_proxy", "REAL"),
    ("psnr_avg", "REAL"),
    ("ssim_all", "REAL"),
    ("vmaf", "REAL"),
    ("playable_duration_seconds", "REAL"),
    ("video_quality_notes", "TEXT"),
]


ALL_COLUMNS = BASE_COLUMNS + EXTENDED_COLUMNS


SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    %s
);
""" % ",\n    ".join("%s %s" % column for column in ALL_COLUMNS)


FIELDS = [name for name, _sql_type in ALL_COLUMNS]


INSERT_FIELDS = [field for field in FIELDS if field != "id"]


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def compute_crc32(path: str) -> str | None:
    if not path or not os.path.isfile(path):
        return None

    crc = 0
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            crc = zlib.crc32(chunk, crc)
    return "%08x" % (crc & 0xFFFFFFFF)


def crc_text(value: str | None) -> str:
    return value.upper() if value else "-"


def timestamp_for_filename() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


class MeasurementStore:
    def __init__(self, workspace_dir: str):
        self.workspace_dir = workspace_dir
        self.data_dir = os.path.join(workspace_dir, "data")
        self.exports_dir = os.path.join(self.data_dir, "exports")
        self.db_path = os.path.join(self.data_dir, "measurements.sqlite3")
        self.ensure_workspace()
        self.init_db()

    def ensure_workspace(self) -> None:
        for path in [
            self.workspace_dir,
            os.path.join(self.workspace_dir, "tools"),
            self.data_dir,
            self.exports_dir,
            os.path.join(self.workspace_dir, "screenshots"),
            os.path.join(self.workspace_dir, "reports"),
            os.path.join(self.workspace_dir, "templates"),
        ]:
            os.makedirs(path, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with closing(self.connect()) as conn:
            conn.execute(SCHEMA)
            self.migrate_db(conn)
            conn.commit()

    def migrate_db(self, conn: sqlite3.Connection) -> None:
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(measurements)").fetchall()
        }
        for name, sql_type in ALL_COLUMNS:
            if name not in existing:
                conn.execute("ALTER TABLE measurements ADD COLUMN %s %s" % (name, sql_type))

    def add_record(self, record: dict) -> int:
        values = {field: record.get(field) for field in INSERT_FIELDS}
        if not values.get("created_at"):
            values["created_at"] = now_text()
        placeholders = ", ".join("?" for _ in INSERT_FIELDS)
        columns = ", ".join(INSERT_FIELDS)
        with closing(self.connect()) as conn:
            cursor = conn.execute(
                f"INSERT INTO measurements ({columns}) VALUES ({placeholders})",
                [values[field] for field in INSERT_FIELDS],
            )
            conn.commit()
            return int(cursor.lastrowid)

    def list_records(self, limit: int = 200) -> list[dict]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM measurements ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_record(self, record_id: int) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM measurements WHERE id = ?",
                (record_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_record(self, record_id: int, updates: dict) -> None:
        allowed = [field for field in INSERT_FIELDS if field in updates]
        if not allowed:
            return
        assignments = ", ".join("%s = ?" % field for field in allowed)
        values = [updates[field] for field in allowed]
        values.append(record_id)
        with closing(self.connect()) as conn:
            conn.execute(
                "UPDATE measurements SET %s WHERE id = ?" % assignments,
                values,
            )
            conn.commit()

    def delete_record(self, record_id: int) -> None:
        with closing(self.connect()) as conn:
            conn.execute("DELETE FROM measurements WHERE id = ?", (record_id,))
            conn.commit()

    def export_csv(self, path: str | None = None) -> str:
        if path is None:
            path = os.path.join(
                self.exports_dir,
                "measurements_%s.csv" % timestamp_for_filename(),
            )

        rows = self.list_records(limit=100000)
        with open(path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row.get(field) for field in FIELDS})
        return path
