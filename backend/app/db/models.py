import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    """RF-10: Usuarios, contraseñas y roles (admin, tecnico, analista, consulta)."""
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class GeoFeature(Base):
    """RF-01: Puntos con elevación (m.s.n.m.) y polígonos de zonas geográficas de estudio."""
    __tablename__ = "geo_features"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    feature_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # "Point" | "Polygon"
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_msnm: Mapped[float | None] = mapped_column(Float, nullable=True)
    coordinates_json: Mapped[list | dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class TerrainDEM(Base):
    """RF-02: Modelos Digitales de Elevación (DEM) para generación de terreno 3D."""
    __tablename__ = "terrain_dems"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    rows: Mapped[int] = mapped_column(Integer, nullable=False)
    cols: Mapped[int] = mapped_column(Integer, nullable=False)
    min_lat: Mapped[float] = mapped_column(Float, nullable=False)
    max_lat: Mapped[float] = mapped_column(Float, nullable=False)
    min_lon: Mapped[float] = mapped_column(Float, nullable=False)
    max_lon: Mapped[float] = mapped_column(Float, nullable=False)
    min_elevation: Mapped[float] = mapped_column(Float, nullable=False)
    max_elevation: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_grid: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Station(Base):
    """RF-03: Estaciones de monitoreo ambiental."""
    __tablename__ = "stations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_msnm: Mapped[float] = mapped_column(Float, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    measurements: Mapped[list["Measurement"]] = relationship(
        back_populates="station", cascade="all, delete-orphan"
    )
    weather_observations: Mapped[list["WeatherObservation"]] = relationship(
        back_populates="station", cascade="all, delete-orphan"
    )


class Measurement(Base):
    """RF-04: Registro de concentraciones de contaminantes atmosféricos."""
    __tablename__ = "measurements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    station_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("stations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    pollutant: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    station: Mapped["Station"] = relationship(back_populates="measurements")


class WeatherObservation(Base):
    """RF-05: Registro de variables meteorológicas asociadas a estaciones."""
    __tablename__ = "weather_observations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    station_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("stations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    temperature_c: Mapped[float] = mapped_column(Float, nullable=False)
    wind_speed: Mapped[float] = mapped_column(Float, nullable=False)
    wind_speed_unit: Mapped[str] = mapped_column(String(10), nullable=False, default="m/s")
    wind_direction_deg: Mapped[float] = mapped_column(Float, nullable=False)
    wind_direction_cardinal: Mapped[str] = mapped_column(String(5), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    station: Mapped["Station"] = relationship(back_populates="weather_observations")


class PollutantConfig(Base):
    """RF-04.10 y RF-07.2: Rangos válidos configurables y umbrales de clasificación."""
    __tablename__ = "pollutant_configs"

    pollutant: Mapped[str] = mapped_column(String(20), primary_key=True)
    default_unit: Mapped[str] = mapped_column(String(20), nullable=False)
    min_valid: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_valid: Mapped[float] = mapped_column(Float, nullable=False)
    moderate_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    unhealthy_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    critical_threshold: Mapped[float] = mapped_column(Float, nullable=False)
