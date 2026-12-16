from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from limna_api.buoy import (
    FIELDS, FakeBuoySource, flux_latest, flux_readings, latest_from_fields, rows_to_readings,
)
from limna_api.db import Store
from limna_api.main import create_app
from limna_api.settings import Settings

NOW = datetime(2026, 12, 2, 14, 7, tzinfo=timezone.utc)


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=tmp_path / "test.db")
    app = create_app(settings, buoy=FakeBuoySource(now=NOW), store=Store(settings.db_path))
    with TestClient(app) as c:
        yield c


# --- Health and buoy ----------------------------------------------------------

def test_health_says_which_source(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "buoySource": "fake", "db": True}


def test_latest_has_the_buoys_own_field_names(client):
    r = client.get("/api/buoys/LIMNA-001/latest").json()
    assert r["buoyId"] == "LIMNA-001"
    assert r["reading"]["t"] == "2026-12-02T14:00:00Z"   # rounded down to the quarter
    assert set(r["reading"]) == {"t", *FIELDS}


def test_readings_cover_the_asked_hours(client):
    r = client.get("/api/buoys/LIMNA-001/readings?hours=6&every=1h").json()
    assert [x["t"] for x in r["readings"]] == [f"2026-12-02T{h:02d}:00:00Z" for h in range(8, 15)]


def test_fake_readings_are_the_same_every_run():
    a = FakeBuoySource(now=NOW).readings("LIMNA-001", 24, "15m")
    b = FakeBuoySource(now=NOW).readings("LIMNA-001", 24, "15m")
    assert a == b and len(a) == 97


@pytest.mark.parametrize("path", [
    "/api/buoys/bad id/latest",
    '/api/buoys/x") or true or ("/latest',
    "/api/buoys/LIMNA-001/readings?every=5s",
    "/api/buoys/LIMNA-001/readings?hours=0",
])
def test_bad_input_is_refused(client, path):
    assert client.get(path).status_code in (404, 422)


def test_flux_only_takes_plain_ids():
    with pytest.raises(ValueError):
        flux_latest("limna", "limna", 'x" or r.boj != "')
    with pytest.raises(ValueError):
        flux_readings("limna", "limna", "LIMNA-001", 24, "1w")
    q = flux_readings("limna", "limna", "LIMNA-001", 24, "15m")
    assert 'r.boj == "LIMNA-001"' in q and "aggregateWindow(every: 15m" in q


def test_rows_to_readings_skips_missing_and_nan():
    rows = rows_to_readings([
        {"_time": NOW, "ph": 7.4, "orp": float("nan"), "batt": 13}, {"ph": 7.0},
    ])
    assert rows == [{"t": "2026-12-02T14:07:00Z", "ph": 7.4, "batt": 13.0}]


def test_latest_leaves_out_a_sensor_that_went_quiet():
    old = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
    reading = latest_from_fields([
        {"_field": "ph", "_value": 7.3, "_time": NOW},
        {"_field": "turb", "_value": 15.0, "_time": old},
    ])
    assert reading == {"t": "2026-12-02T14:07:00Z", "ph": 7.3}
    assert latest_from_fields([]) is None


# --- Farm ---------------------------------------------------------------------

def test_the_demo_farm_is_there_from_the_start(client):
    r = client.get("/api/farms/farm-1")
    assert r.status_code == 200
    config = r.json()["config"]
    assert config["farm"]["name"] == "Ekeby gård"
    assert config["pond"]["buoyId"] == "LIMNA-001"
    assert [f["name"] for f in config["fields"]] == ["Hemåkern", "Dammskiftet", "Norrgärdet", "Backen"]


def test_saving_the_farm_keeps_unknown_keys(client):
    config = client.get("/api/farms/farm-1").json()["config"]
    config["pump"]["flowM3h"] = 80
    config["somethingNew"] = {"x": 1}
    assert client.put("/api/farms/farm-1", json=config).status_code == 200
    again = client.get("/api/farms/farm-1").json()["config"]
    assert again["pump"]["flowM3h"] == 80 and again["somethingNew"] == {"x": 1}


def test_farm_id_must_match_the_address(client):
    config = client.get("/api/farms/farm-1").json()["config"]
    assert client.put("/api/farms/farm-2", json=config).status_code == 422


def test_unknown_farm_is_404(client):
    assert client.get("/api/farms/nope").status_code == 404
    assert client.get("/api/farms/nope/irrigations").status_code == 404


# --- Irrigation log -----------------------------------------------------------

def test_log_list_and_undo_an_irrigation(client):
    r = client.post("/api/farms/farm-1/irrigations",
                    json={"fieldId": "f1", "date": "2026-12-01", "mm": 25, "volumeM3": 750})
    assert r.status_code == 201
    entry = r.json()
    assert entry["fieldId"] == "f1" and entry["source"] == "manual" and entry["id"].startswith("irr-")

    listed = client.get("/api/farms/farm-1/irrigations?from=2026-12-01&to=2026-12-01").json()["irrigations"]
    assert [e["id"] for e in listed] == [entry["id"]]
    assert client.get("/api/farms/farm-1/irrigations?from=2026-12-02").json()["irrigations"] == []

    assert client.delete(f"/api/farms/farm-1/irrigations/{entry['id']}").status_code == 204
    assert client.get("/api/farms/farm-1/irrigations").json()["irrigations"] == []
    assert client.delete(f"/api/farms/farm-1/irrigations/{entry['id']}").status_code == 404


def test_the_apps_own_log_ids_are_accepted(client):
    r = client.post("/api/farms/farm-1/irrigations", json={
        "id": "manual-f2#1796229000000", "fieldId": "f2", "date": "2026-12-01", "mm": 18, "volumeM3": 360,
        "ts": 1796229000000})
    assert r.status_code == 201 and r.json()["id"] == "manual-f2#1796229000000"


def test_the_apps_key_is_kept_and_a_retry_is_harmless(client):
    body = {"id": "f1:2026-12-02#1", "key": "f1:2026-12-02", "fieldId": "f1",
            "date": "2026-12-02", "mm": 26, "volumeM3": 780}
    assert client.post("/api/farms/farm-1/irrigations", json=body).status_code == 201
    assert client.post("/api/farms/farm-1/irrigations", json=body).status_code == 201
    listed = client.get("/api/farms/farm-1/irrigations").json()["irrigations"]
    assert len(listed) == 1 and listed[0]["key"] == "f1:2026-12-02"


@pytest.mark.parametrize("body", [
    {"fieldId": "f9", "date": "2026-12-01", "mm": 25, "volumeM3": 750},     # no such field
    {"fieldId": "f1", "date": "igår", "mm": 25, "volumeM3": 750},           # not a date
    {"fieldId": "f1", "date": "2026-12-01", "mm": 0, "volumeM3": 750},      # nothing watered
    {"fieldId": "f1", "date": "2026-12-01", "mm": 25},                      # volume missing
])
def test_bad_irrigations_are_refused(client, body):
    assert client.post("/api/farms/farm-1/irrigations", json=body).status_code == 422


def test_cors_lets_the_local_preview_in(client):
    r = client.options("/api/health", headers={
        "Origin": "http://localhost:5191", "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5191"
    r = client.options("/api/health", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


def test_the_database_takes_many_requests_at_once(tmp_path):
    """FastAPI answers requests in parallel threads; they share one SQLite connection."""
    from concurrent.futures import ThreadPoolExecutor

    store = Store(tmp_path / "parallel.db")

    def log(i):
        store.add_irrigation("farm-1", {"id": f"p-{i}", "fieldId": "f1", "date": "2026-12-02",
                                        "mm": 5, "volumeM3": 150})
        return len(store.irrigations("farm-1"))

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(log, range(200)))
    assert len(store.irrigations("farm-1")) == 200
    store.close()
