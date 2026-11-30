import math
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.geo import validate_lat_lon


class TerrainDEMCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float
    elevation_grid: list[list[float]] = Field(
        ..., description="Matriz 2D [filas][columnas] de elevaciones en m.s.n.m. (de sur a norte, oeste a este)."
    )

    @model_validator(mode="after")
    def validate_dem(self) -> "TerrainDEMCreate":
        validate_lat_lon(self.min_lat, self.min_lon)
        validate_lat_lon(self.max_lat, self.max_lon)
        if self.min_lat >= self.max_lat:
            raise ValueError("'min_lat' debe ser menor que 'max_lat'.")
        if self.min_lon >= self.max_lon:
            raise ValueError("'min_lon' debe ser menor que 'max_lon'.")
        if len(self.elevation_grid) < 2:
            raise ValueError("La grilla DEM debe tener al menos 2 filas.")
        cols = len(self.elevation_grid[0])
        if cols < 2:
            raise ValueError("La grilla DEM debe tener al menos 2 columnas.")
        for r_idx, row in enumerate(self.elevation_grid):
            if len(row) != cols:
                raise ValueError(f"La fila {r_idx} tiene {len(row)} columnas; se esperaban {cols}.")
            for val in row:
                if math.isnan(val) or math.isinf(val) or not (-500.0 <= val <= 9000.0):
                    raise ValueError(f"Elevación fuera de rango válido (-500 a 9000 m.s.n.m.): {val}")
        return self


class TerrainDEMSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    rows: int
    cols: int
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float
    min_elevation: float
    max_elevation: float
    created_at: datetime
