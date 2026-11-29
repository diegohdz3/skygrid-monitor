from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.geo import validate_lat_lon


class StationCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    name: str = Field(..., min_length=2, max_length=150)
    description: str | None = None
    location_name: str | None = None
    latitude: float
    longitude: float
    elevation_msnm: float = Field(..., ge=-500.0, le=9000.0)
    is_active: bool = True

    @field_validator("latitude")
    @classmethod
    def check_lat(cls, v: float) -> float:
        validate_lat_lon(v, 0.0)
        return v

    @field_validator("longitude")
    @classmethod
    def check_lon(cls, v: float) -> float:
        validate_lat_lon(0.0, v)
        return v


class StationUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=2, max_length=40)
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    location_name: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    elevation_msnm: float | None = Field(default=None, ge=-500.0, le=9000.0)
    is_active: bool | None = None


class StationStatusPatch(BaseModel):
    is_active: bool


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    code: str
    name: str
    description: str | None
    location_name: str | None
    latitude: float
    longitude: float
    elevation_msnm: float
    is_active: bool
    created_at: datetime


class MeasurementSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    pollutant: str
    value: float
    unit: str
    measured_at: datetime


class WeatherSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    temperature_c: float
    wind_speed: float
    wind_speed_unit: str
    wind_direction_deg: float
    wind_direction_cardinal: str
    observed_at: datetime


class StationHistoryOut(BaseModel):
    station: StationOut
    measurements: list[MeasurementSummaryOut]
    weather_observations: list[WeatherSummaryOut]
