import math
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

POLLUTANT_ALIASES: dict[str, str] = {
    "PM2.5": "PM2.5",
    "PM25": "PM2.5",
    "PM_25": "PM2.5",
    "PM10": "PM10",
    "PM_10": "PM10",
    "NO2": "NO2",
    "NO₂": "NO2",
    "SO2": "SO2",
    "SO₂": "SO2",
    "CO": "CO",
    "O3": "O3",
    "O₃": "O3",
}

UNIT_ALIASES: dict[str, str] = {
    "ug/m3": "ug/m3",
    "µg/m³": "ug/m3",
    "ug/m³": "ug/m3",
    "μg/m3": "ug/m3",
    "μg/m³": "ug/m3",
    "ppm": "ppm",
}


def normalize_pollutant(raw: str) -> str:
    key = raw.strip().upper()
    if key not in POLLUTANT_ALIASES:
        raise ValueError(
            f"Contaminante no soportado '{raw}'. Valores válidos: PM2.5, PM10, NO2, SO2, CO, O3."
        )
    return POLLUTANT_ALIASES[key]


def normalize_unit(raw: str) -> str:
    key = raw.strip().lower()
    if key not in UNIT_ALIASES:
        raise ValueError(f"Unidad no soportada '{raw}'. Usa 'ug/m3' o 'ppm'.")
    return UNIT_ALIASES[key]


class MeasurementCreate(BaseModel):
    station_id: str | None = None
    station_code: str | None = None
    pollutant: str
    value: float
    unit: str = "ug/m3"
    measured_at: datetime

    @field_validator("pollutant")
    @classmethod
    def check_pollutant(cls, v: str) -> str:
        return normalize_pollutant(v)

    @field_validator("unit")
    @classmethod
    def check_unit(cls, v: str) -> str:
        return normalize_unit(v)

    @field_validator("value")
    @classmethod
    def check_numeric(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("El valor registrado debe ser un número finito válido.")
        return v

    @model_validator(mode="after")
    def check_station_ref(self) -> "MeasurementCreate":
        if not self.station_id and not self.station_code:
            raise ValueError("Debes proporcionar 'station_id' o 'station_code'.")
        return self


class MeasurementUpdate(BaseModel):
    pollutant: str | None = None
    value: float | None = None
    unit: str | None = None
    measured_at: datetime | None = None

    @field_validator("pollutant")
    @classmethod
    def check_pollutant(cls, v: str | None) -> str | None:
        return normalize_pollutant(v) if v is not None else None

    @field_validator("unit")
    @classmethod
    def check_unit(cls, v: str | None) -> str | None:
        return normalize_unit(v) if v is not None else None

    @field_validator("value")
    @classmethod
    def check_numeric(cls, v: float | None) -> float | None:
        if v is not None and (math.isnan(v) or math.isinf(v)):
            raise ValueError("El valor debe ser un número finito válido.")
        return v


class MeasurementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    station_id: str
    station_code: str | None = None
    station_name: str | None = None
    pollutant: str
    value: float
    unit: str
    measured_at: datetime
    created_at: datetime


class PollutantConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pollutant: str
    default_unit: str
    min_valid: float
    max_valid: float
    moderate_threshold: float
    unhealthy_threshold: float
    critical_threshold: float


class PollutantConfigUpdate(BaseModel):
    default_unit: str | None = None
    min_valid: float | None = Field(default=None, ge=0.0)
    max_valid: float | None = Field(default=None, gt=0.0)
    moderate_threshold: float | None = Field(default=None, gt=0.0)
    unhealthy_threshold: float | None = Field(default=None, gt=0.0)
    critical_threshold: float | None = Field(default=None, gt=0.0)

    @field_validator("default_unit")
    @classmethod
    def check_default_unit(cls, v: str | None) -> str | None:
        return normalize_unit(v) if v is not None else None
