import math
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CARDINAL_DIRS = [
    "N", "NNE", "NE", "ENE",
    "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW",
    "W", "WNW", "NW", "NNW",
]

SPANISH_CARDINAL_MAP: dict[str, str] = {
    "O": "W",
    "NO": "NW",
    "SO": "SW",
    "ONO": "WNW",
    "OSO": "WSW",
    "NNO": "NNW",
    "SSO": "SSW",
}

CARDINAL_TO_DEG: dict[str, float] = {name: idx * 22.5 for idx, name in enumerate(CARDINAL_DIRS)}


def deg_to_cardinal(deg: float) -> str:
    norm = deg % 360.0
    idx = int((norm + 11.25) // 22.5) % 16
    return CARDINAL_DIRS[idx]


def normalize_cardinal(raw: str) -> str:
    clean = raw.strip().upper()
    clean = SPANISH_CARDINAL_MAP.get(clean, clean)
    if clean not in CARDINAL_TO_DEG:
        raise ValueError(
            f"Punto cardinal inválido '{raw}'. Usa N, NE, E, SE, S, SW/SO, W/O, NW/NO, etc."
        )
    return clean


class WeatherCreate(BaseModel):
    station_id: str | None = None
    station_code: str | None = None
    temperature_c: float = Field(..., ge=-60.0, le=65.0)
    wind_speed: float = Field(..., ge=0.0, le=150.0)
    wind_speed_unit: Literal["m/s", "km/h"] = "m/s"
    wind_direction_deg: float | None = Field(default=None, ge=0.0, le=360.0)
    wind_direction_cardinal: str | None = None
    observed_at: datetime

    @field_validator("temperature_c", "wind_speed")
    @classmethod
    def check_finite(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("El valor numérico no puede ser NaN o infinito.")
        return v

    @model_validator(mode="after")
    def resolve_station_and_wind_dir(self) -> "WeatherCreate":
        if not self.station_id and not self.station_code:
            raise ValueError("Debes proporcionar 'station_id' o 'station_code'.")

        if self.wind_direction_deg is None and not self.wind_direction_cardinal:
            raise ValueError(
                "Debes indicar la dirección del viento en grados ('wind_direction_deg') "
                "o punto cardinal ('wind_direction_cardinal')."
            )

        if self.wind_direction_cardinal:
            norm_card = normalize_cardinal(self.wind_direction_cardinal)
            self.wind_direction_cardinal = norm_card
            if self.wind_direction_deg is None:
                self.wind_direction_deg = CARDINAL_TO_DEG[norm_card]
        else:
            assert self.wind_direction_deg is not None
            self.wind_direction_cardinal = deg_to_cardinal(self.wind_direction_deg)

        return self


class WeatherUpdate(BaseModel):
    temperature_c: float | None = Field(default=None, ge=-60.0, le=65.0)
    wind_speed: float | None = Field(default=None, ge=0.0, le=150.0)
    wind_speed_unit: Literal["m/s", "km/h"] | None = None
    wind_direction_deg: float | None = Field(default=None, ge=0.0, le=360.0)
    wind_direction_cardinal: str | None = None
    observed_at: datetime | None = None


class WeatherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    station_id: str
    station_code: str | None = None
    station_name: str | None = None
    temperature_c: float
    wind_speed: float
    wind_speed_unit: str
    wind_direction_deg: float
    wind_direction_cardinal: str
    observed_at: datetime
    created_at: datetime
