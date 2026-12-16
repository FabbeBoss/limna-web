"""The farm's own data in SQLite: its settings and the irrigations it has logged.

Today the app keeps both in the browser (app/js/store.js). Here they live on the
server, so every phone on the farm sees the same thing. SQLite is enough for one
pilot farm; the tables are already per farm for when more come.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from functools import wraps
from pathlib import Path

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS farm (
  id          TEXT PRIMARY KEY,
  config      TEXT NOT NULL,          -- the same JSON as DEFAULT_CONFIG in app/js/defaults.js
  updated_at  INTEGER NOT NULL        -- ms since 1970, like Date.now()
);
CREATE TABLE IF NOT EXISTS irrigation (
  id          TEXT PRIMARY KEY,
  farm_id     TEXT NOT NULL REFERENCES farm(id) ON DELETE CASCADE,
  field_id    TEXT NOT NULL,
  date        TEXT NOT NULL,          -- YYYY-MM-DD, the night it was watered
  mm          REAL NOT NULL,
  volume_m3   REAL NOT NULL,
  source      TEXT NOT NULL,          -- 'manual' (logged in the app), later 'pump'
  ts          INTEGER NOT NULL,       -- ms since 1970, when it was logged
  key         TEXT                    -- the app's own key for the planned pass, if any
);
CREATE INDEX IF NOT EXISTS irrigation_farm_date ON irrigation(farm_id, date);
"""


def _locked(method):
    """FastAPI runs requests in parallel threads, and one SQLite connection must not be
    used by two of them at once. Each call takes the lock, so they queue instead."""
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


class Store:
    def __init__(self, path: Path | str):
        self._path = str(path)
        self._lock = threading.Lock()
        # One shared connection, used one call at a time (see _locked).
        self._db = sqlite3.connect(self._path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._seed()

    def _migrate(self) -> None:
        """Columns added after a database was first made."""
        cols = {r["name"] for r in self._db.execute("PRAGMA table_info(irrigation)")}
        if "key" not in cols:
            with self._db:
                self._db.execute("ALTER TABLE irrigation ADD COLUMN key TEXT")

    def _seed(self) -> None:
        """The demo farm, so a fresh database answers the same as the demo app."""
        for path in SEED_DIR.glob("*.json"):
            config = json.loads(path.read_text(encoding="utf-8"))
            farm_id = config["farm"]["id"]
            with self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO farm (id, config, updated_at) VALUES (?, ?, ?)",
                    (farm_id, json.dumps(config, ensure_ascii=False), _now_ms()))

    @_locked
    def ok(self) -> bool:
        try:
            self._db.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    # --- Farm ---------------------------------------------------------------

    @_locked
    def farm(self, farm_id: str) -> dict | None:
        row = self._db.execute("SELECT config, updated_at FROM farm WHERE id = ?", (farm_id,)).fetchone()
        return {"config": json.loads(row["config"]), "updatedAt": row["updated_at"]} if row else None

    @_locked
    def save_farm(self, farm_id: str, config: dict) -> dict:
        ts = _now_ms()
        with self._db:
            self._db.execute(
                "INSERT INTO farm (id, config, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET config = excluded.config, updated_at = excluded.updated_at",
                (farm_id, json.dumps(config, ensure_ascii=False), ts))
        return {"config": config, "updatedAt": ts}

    # --- Irrigation log -------------------------------------------------------

    @_locked
    def irrigations(self, farm_id: str, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        sql = "SELECT * FROM irrigation WHERE farm_id = ?"
        args: list = [farm_id]
        if date_from:
            sql += " AND date >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND date <= ?"
            args.append(date_to)
        sql += " ORDER BY date, ts"
        return [_irrigation(r) for r in self._db.execute(sql, args)]

    @_locked
    def add_irrigation(self, farm_id: str, entry: dict) -> dict:
        row = {
            "id": entry.get("id") or f"irr-{uuid.uuid4().hex[:12]}",
            "farm_id": farm_id,
            "field_id": entry["fieldId"],
            "date": entry["date"],
            "mm": entry["mm"],
            "volume_m3": entry["volumeM3"],
            "source": entry.get("source", "manual"),
            "ts": entry.get("ts") or _now_ms(),
            "key": entry.get("key"),
        }
        with self._db:
            # The same id twice is the app retrying after a lost answer: keep the first.
            self._db.execute(
                "INSERT OR IGNORE INTO irrigation (id, farm_id, field_id, date, mm, volume_m3, source, ts, key) "
                "VALUES (:id, :farm_id, :field_id, :date, :mm, :volume_m3, :source, :ts, :key)", row)
        return _irrigation(row)

    @_locked
    def delete_irrigation(self, farm_id: str, irrigation_id: str) -> bool:
        with self._db:
            cur = self._db.execute("DELETE FROM irrigation WHERE farm_id = ? AND id = ?", (farm_id, irrigation_id))
        return cur.rowcount > 0

    @_locked
    def close(self) -> None:
        self._db.close()


def _irrigation(r) -> dict:
    """Database row → the shape the app's log already uses (camelCase)."""
    return {
        "id": r["id"], "fieldId": r["field_id"], "date": r["date"], "mm": r["mm"],
        "volumeM3": r["volume_m3"], "source": r["source"], "ts": r["ts"],
        **({"key": r["key"]} if r["key"] else {}),
    }


def _now_ms() -> int:
    return int(time.time() * 1000)
