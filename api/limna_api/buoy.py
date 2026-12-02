"""Buoy readings: from InfluxDB, or made up when there is no database.

Both sources give the same shape, one dict per reading:

    {"t": "2026-12-02T14:15:00Z", "ph": 7.42, "orp": 251.3, "turb": 11.8,
     "temp": 6.1, "temp_d": 0.2, "batt": 13.1}

    ph      pH
    orp     redox potential, mV
    turb    turbidity, NTU
    temp    water temperature, °C, from the sensor the profile names primary
    temp_d  largest gap between the buoy's thermometers, °C: a drift check, not a
            temperature. Above 0.8 the sensors disagree.
    batt    battery, volt (not percent)

The field names are the buoy's own (laptop/poller.py in the buoy chain) and
must not be renamed here: telegraf, the dashboard and the alarm rules use
them too. A field the buoy did not send is simply missing from the dict.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Protocol

# What the buoy sends since the sensor change on 2026-11-23.
FIELDS = ("ph", "orp", "turb", "temp", "temp_d", "batt")

# Ids end up inside a Flux query, so only plain characters get through.
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
EVERY_RE = re.compile(r"^[1-9][0-9]{0,3}(m|h|d)$")


def iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class BuoySource(Protocol):
    name: str

    def latest(self, buoy_id: str) -> dict | None: ...

    def readings(self, buoy_id: str, hours: int, every: str) -> list[dict]: ...


# --- Made-up readings --------------------------------------------------------

class FakeBuoySource:
    """A believable pond in late autumn, every 15 minutes, the same every run.

    Only so the app and the tests have something to show without InfluxDB.
    The numbers are invented and say nothing about a real pond.
    """

    name = "fake"
    STEP = timedelta(minutes=15)

    def __init__(self, now: datetime | None = None):
        self._now = now

    def _now_utc(self) -> datetime:
        now = self._now or datetime.now(timezone.utc)
        return now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)

    @staticmethod
    def _reading(ts: datetime) -> dict:
        hour = ts.hour + ts.minute / 60
        day = math.sin(2 * math.pi * (hour - 9) / 24)     # warmest mid-afternoon
        wobble = math.sin(ts.timestamp() / 5400) * 0.5    # slow, deterministic drift
        temp = 6.0 + 0.8 * day + 0.2 * wobble
        return {
            "t": iso(ts),
            "ph": round(7.4 + 0.15 * day + 0.03 * wobble, 2),
            "orp": round(250 + 18 * day + 6 * wobble, 1),
            "turb": round(12 + 2.5 * wobble, 1),
            "temp": round(temp, 1),
            "temp_d": round(0.2 + 0.05 * wobble, 2),
            "batt": round(13.0 + 0.25 * max(0.0, day), 2),
        }

    def latest(self, buoy_id: str) -> dict | None:
        return self._reading(self._now_utc())

    def readings(self, buoy_id: str, hours: int, every: str) -> list[dict]:
        step = parse_every(every)
        end = self._now_utc()
        start = end - timedelta(hours=hours)
        ts = start + (step - (start - datetime(2000, 1, 1, tzinfo=timezone.utc)) % step) % step
        out = []
        while ts <= end:
            out.append(self._reading(ts))
            ts += step
        return out


def parse_every(every: str) -> timedelta:
    if not EVERY_RE.match(every):
        raise ValueError("every must look like 15m, 1h or 1d")
    n, unit = int(every[:-1]), every[-1]
    return {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[unit]


# --- InfluxDB ----------------------------------------------------------------

def flux_latest(bucket: str, measurement: str, buoy_id: str) -> str:
    """The last value of each field from one buoy, one record per field (not pivoted:
    a field the buoy stopped sending would otherwise hide the newest reading)."""
    _check(buoy_id)
    return f'''
from(bucket: "{bucket}")
  |> range(start: -30d)
  |> filter(fn: (r) => r._measurement == "{measurement}" and r.boj == "{buoy_id}")
  |> filter(fn: (r) => {_field_filter()})
  |> last()
'''


def latest_from_fields(records) -> dict | None:
    """One record per field (from flux_latest) → one reading, stamped with the newest time.
    Fields older than the newest by more than an hour are left out, so a sensor that has
    gone quiet does not pass off an old value as current."""
    by_field = {}
    for rec in records:
        values = rec if isinstance(rec, dict) else rec.values
        f, v, ts = values.get("_field"), values.get("_value"), values.get("_time")
        if f in FIELDS and isinstance(v, (int, float)) and isinstance(ts, datetime):
            by_field[f] = (ts, float(v))
    if not by_field:
        return None
    newest = max(ts for ts, _ in by_field.values())
    reading = {"t": iso(newest)}
    for f in FIELDS:
        if f in by_field and newest - by_field[f][0] <= timedelta(hours=1):
            reading[f] = round(by_field[f][1], 3)
    return reading


def flux_readings(bucket: str, measurement: str, buoy_id: str, hours: int, every: str) -> str:
    """Means over windows of `every`, the last `hours` hours, oldest first."""
    _check(buoy_id)
    parse_every(every)
    return f'''
from(bucket: "{bucket}")
  |> range(start: -{int(hours)}h)
  |> filter(fn: (r) => r._measurement == "{measurement}" and r.boj == "{buoy_id}")
  |> filter(fn: (r) => {_field_filter()})
  |> aggregateWindow(every: {every}, fn: mean, createEmpty: false)
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> sort(columns: ["_time"])
'''


def _field_filter() -> str:
    return " or ".join(f'r._field == "{f}"' for f in FIELDS)


def _check(buoy_id: str) -> None:
    if not ID_RE.match(buoy_id):
        raise ValueError("bad buoy id")


def rows_to_readings(records) -> list[dict]:
    """Flux records (already pivoted) → reading dicts. Missing fields are left out."""
    out = []
    for rec in records:
        values = rec if isinstance(rec, dict) else rec.values
        ts = values.get("_time")
        if ts is None:
            continue
        reading = {"t": iso(ts) if isinstance(ts, datetime) else str(ts)}
        for f in FIELDS:
            v = values.get(f)
            if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)):
                reading[f] = round(float(v), 3)
        out.append(reading)
    return out


class InfluxBuoySource:
    name = "influx"

    def __init__(self, url: str, token: str, org: str, bucket: str, measurement: str):
        from influxdb_client import InfluxDBClient  # only needed when there is a database

        self._client = InfluxDBClient(url=url, token=token, org=org, timeout=10_000)
        self._query = self._client.query_api()
        self._bucket = bucket
        self._measurement = measurement

    def _records(self, flux: str):
        return [rec for table in self._query.query(flux) for rec in table.records]

    def latest(self, buoy_id: str) -> dict | None:
        return latest_from_fields(self._records(flux_latest(self._bucket, self._measurement, buoy_id)))

    def readings(self, buoy_id: str, hours: int, every: str) -> list[dict]:
        return rows_to_readings(self._records(
            flux_readings(self._bucket, self._measurement, buoy_id, hours, every)))

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False
