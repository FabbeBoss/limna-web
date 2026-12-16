"""Settings, read from the environment (or api/.env) once at start.

No secrets live in code. INFLUX_* are the same names the buoy chain uses in
~/Desktop/Modbus/files/.env, so the API can point at the same database.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=value lines, # comments. Real env vars win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    # InfluxDB. With no URL or token the API serves made-up buoy readings
    # instead, so the app and the tests run without the database.
    influx_url: str = ""
    influx_token: str = ""
    influx_org: str = ""
    influx_bucket: str = "limna"
    influx_measurement: str = "limna"   # name_override in telegraf.conf

    # Where the farm's own data is kept (config, irrigation log).
    db_path: Path = API_DIR / "limna.db"

    # Browsers allowed to call the API: the local preview and the live site.
    cors_origins: list[str] = field(default_factory=lambda: [
        "http://localhost:5191", "http://127.0.0.1:5191", "https://limna.se",
    ])

    @property
    def use_influx(self) -> bool:
        return bool(self.influx_url and self.influx_token)


def load_settings() -> Settings:
    _load_dotenv(API_DIR / ".env")
    env = os.environ.get
    origins = env("LIMNA_CORS_ORIGINS")
    return Settings(
        influx_url=env("INFLUX_URL", ""),
        influx_token=env("INFLUX_TOKEN", ""),
        influx_org=env("INFLUX_ORG", ""),
        influx_bucket=env("INFLUX_BUCKET", "limna"),
        influx_measurement=env("INFLUX_MEASUREMENT", "limna"),
        db_path=Path(env("LIMNA_DB", str(API_DIR / "limna.db"))),
        **({"cors_origins": [o.strip() for o in origins.split(",") if o.strip()]} if origins else {}),
    )
