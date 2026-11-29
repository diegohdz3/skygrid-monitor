import math
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


def validate_lat_lon(lat: float, lon: float) -> None:
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        raise ValueError("Las coordenadas no pueden ser NaN o infinito.")
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitud inválida ({lat}): debe estar entre -90 y 90 grados.")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Longitud inválida ({lon}): debe estar entre -180 y 180 grados.")


class GeoZoneCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    description: str | None = None
    feature_type: Literal["Point", "Polygon"]
    latitude: float | None = None
    longitude: float | None = None
    elevation_msnm: float | None = Field(default=None, ge=-500.0, le=9000.0)
    polygon_coordinates: list[list[float]] | None = Field(
        default=None,
        description="Lista de pares [longitud, latitud] que delimitan el polígono.",
    )

    @model_validator(mode="after")
    def check_geometry(self) -> "GeoZoneCreate":
        if self.feature_type == "Point":
            if self.latitude is None or self.longitude is None:
                raise ValueError("Para 'Point' se requieren 'latitude' y 'longitude'.")
            validate_lat_lon(self.latitude, self.longitude)
        elif self.feature_type == "Polygon":
            if not self.polygon_coordinates or len(self.polygon_coordinates) < 3:
                raise ValueError("Un polígono requiere al menos 3 vértices [longitud, latitud].")
            for pair in self.polygon_coordinates:
                if len(pair) < 2:
                    raise ValueError("Cada vértice del polígono debe tener [longitud, latitud].")
                lon, lat = float(pair[0]), float(pair[1])
                validate_lat_lon(lat, lon)
        return self


class GeoZoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    elevation_msnm: float | None = Field(default=None, ge=-500.0, le=9000.0)
    polygon_coordinates: list[list[float]] | None = None


class GeoZoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    feature_type: str
    latitude: float | None
    longitude: float | None
    elevation_msnm: float | None
    coordinates_json: list | dict
    created_at: datetime
