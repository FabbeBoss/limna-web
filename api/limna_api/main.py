"""LIMNA API, the first skeleton.

    GET    /api/health
    GET    /api/buoys/{buoy_id}/latest
    GET    /api/buoys/{buoy_id}/readings?hours=24&every=15m
    GET    /api/farms/{farm_id}
    PUT    /api/farms/{farm_id}
    GET    /api/farms/{farm_id}/irrigations?from=YYYY-MM-DD&to=YYYY-MM-DD
    POST   /api/farms/{farm_id}/irrigations
    DELETE /api/farms/{farm_id}/irrigations/{irrigation_id}

Start:  .venv/bin/uvicorn limna_api.main:app --reload --port 8000
Docs:   http://localhost:8000/docs

No login yet: anyone who can reach the API can change a farm. Fine on a
laptop, not on the internet. See README.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from .buoy import FakeBuoySource, InfluxBuoySource, BuoySource
from .db import Store
from .settings import Settings, load_settings

Id = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,40}$")]


def create_app(settings: Settings | None = None, buoy: BuoySource | None = None, store: Store | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.buoy = buoy or (
            InfluxBuoySource(settings.influx_url, settings.influx_token, settings.influx_org,
                             settings.influx_bucket, settings.influx_measurement)
            if settings.use_influx else FakeBuoySource())
        app.state.store = store or Store(settings.db_path)
        yield
        if store is None:
            app.state.store.close()

    app = FastAPI(title="LIMNA API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "PUT", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    _routes(app)
    return app


def get_buoy(request: Request) -> BuoySource:
    return request.app.state.buoy


def get_store(request: Request) -> Store:
    return request.app.state.store


# --- Request bodies -----------------------------------------------------------

class FarmConfig(BaseModel):
    """The farm as the app stores it. Only the parts the API relies on are checked;
    everything else is kept as it is, so the app can grow without API changes."""

    model_config = {"extra": "allow"}
    farm: dict
    pond: dict
    fields: list[dict]

    @field_validator("farm")
    @classmethod
    def farm_has_id(cls, v: dict) -> dict:
        if not isinstance(v.get("id"), str):
            raise ValueError("farm.id is missing")
        return v


class IrrigationIn(BaseModel):
    fieldId: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    date: date
    mm: float = Field(gt=0, le=200)
    volumeM3: float = Field(ge=0, le=100_000)
    source: str = Field(default="manual", pattern=r"^(manual|pump)$")
    id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_#:-]{1,80}$")
    ts: int | None = None
    key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_#:-]{1,80}$")


# --- Routes -------------------------------------------------------------------

def _routes(app: FastAPI) -> None:

    @app.get("/api/health")
    def health(buoy: BuoySource = Depends(get_buoy), store: Store = Depends(get_store)):
        out = {"status": "ok", "buoySource": buoy.name, "db": store.ok()}
        if isinstance(buoy, InfluxBuoySource):
            out["influx"] = buoy.ping()
            if not out["influx"]:
                out["status"] = "degraded"
        return out

    @app.get("/api/buoys/{buoy_id}/latest")
    def buoy_latest(buoy_id: Id, buoy: BuoySource = Depends(get_buoy)):
        reading = _call(lambda: buoy.latest(buoy_id))
        if reading is None:
            raise HTTPException(404, "Inga mätvärden från bojen de senaste 30 dygnen.")
        return {"buoyId": buoy_id, "source": buoy.name, "reading": reading}

    @app.get("/api/buoys/{buoy_id}/readings")
    def buoy_readings(
        buoy_id: Id,
        hours: int = Query(24, ge=1, le=24 * 200),
        every: str = Query("15m", pattern=r"^[1-9][0-9]{0,3}(m|h|d)$"),
        buoy: BuoySource = Depends(get_buoy),
    ):
        rows = _call(lambda: buoy.readings(buoy_id, hours, every))
        return {"buoyId": buoy_id, "source": buoy.name, "hours": hours, "every": every, "readings": rows}

    @app.get("/api/farms/{farm_id}")
    def farm_get(farm_id: Id, store: Store = Depends(get_store)):
        farm = store.farm(farm_id)
        if farm is None:
            raise HTTPException(404, "Gården finns inte.")
        return farm

    @app.put("/api/farms/{farm_id}")
    def farm_put(farm_id: Id, body: FarmConfig, store: Store = Depends(get_store)):
        config = body.model_dump()
        if config["farm"]["id"] != farm_id:
            raise HTTPException(422, "farm.id i datan stämmer inte med adressen.")
        return store.save_farm(farm_id, config)

    @app.get("/api/farms/{farm_id}/irrigations")
    def irrigations_get(
        farm_id: Id,
        date_from: date | None = Query(None, alias="from"),
        date_to: date | None = Query(None, alias="to"),
        store: Store = Depends(get_store),
    ):
        _farm_or_404(store, farm_id)
        return {"irrigations": store.irrigations(
            farm_id, date_from.isoformat() if date_from else None, date_to.isoformat() if date_to else None)}

    @app.post("/api/farms/{farm_id}/irrigations", status_code=201)
    def irrigations_post(farm_id: Id, body: IrrigationIn, store: Store = Depends(get_store)):
        farm = _farm_or_404(store, farm_id)
        if body.fieldId not in {f.get("id") for f in farm["config"]["fields"]}:
            raise HTTPException(422, "Fältet finns inte på gården.")
        entry = body.model_dump()
        entry["date"] = body.date.isoformat()
        return store.add_irrigation(farm_id, entry)

    @app.delete("/api/farms/{farm_id}/irrigations/{irrigation_id}", status_code=204)
    def irrigations_delete(
        farm_id: Id,
        irrigation_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_#:-]{1,80}$")],
        store: Store = Depends(get_store),
    ):
        if not store.delete_irrigation(farm_id, irrigation_id):
            raise HTTPException(404, "Bevattningen finns inte.")


def _farm_or_404(store: Store, farm_id: str) -> dict:
    farm = store.farm(farm_id)
    if farm is None:
        raise HTTPException(404, "Gården finns inte.")
    return farm


def _call(fn):
    """Database trouble becomes a 503 with a plain message, not a stack trace."""
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001 - the client only needs to know it failed
        raise HTTPException(503, "Kunde inte läsa bojens data just nu.") from e


app = create_app()
