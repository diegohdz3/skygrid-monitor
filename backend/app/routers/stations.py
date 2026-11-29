from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_roles
from app.db.models import Measurement, Station, User, WeatherObservation
from app.db.session import get_db
from app.schemas.station import (
    MeasurementSummaryOut,
    StationCreate,
    StationHistoryOut,
    StationOut,
    StationStatusPatch,
    StationUpdate,
    WeatherSummaryOut,
)

router = APIRouter(prefix="/stations", tags=["RF-03: Estaciones de Monitoreo"])


@router.get("", response_model=list[StationOut])
def list_stations(
    active_only: bool = Query(default=False, description="Filtrar solo estaciones activas"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Station]:
    query = db.query(Station)
    if active_only:
        query = query.filter(Station.is_active.is_(True))
    return query.order_by(Station.code.asc()).all()


@router.post("", response_model=StationOut, status_code=status.HTTP_201_CREATED)
def create_station(
    payload: StationCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> Station:
    existing = db.query(Station).filter(Station.code == payload.code.upper()).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una estación con el código '{payload.code.upper()}'.",
        )
    station = Station(
        code=payload.code.upper(),
        name=payload.name,
        description=payload.description,
        location_name=payload.location_name,
        latitude=payload.latitude,
        longitude=payload.longitude,
        elevation_msnm=payload.elevation_msnm,
        is_active=payload.is_active,
    )
    db.add(station)
    db.commit()
    db.refresh(station)
    return station


@router.get("/{station_id}", response_model=StationOut)
def get_station(
    station_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Station:
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada.")
    return station


@router.put("/{station_id}", response_model=StationOut)
def update_station(
    station_id: str,
    payload: StationUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> Station:
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada.")

    if payload.code and payload.code.upper() != station.code:
        conflict = db.query(Station).filter(Station.code == payload.code.upper()).first()
        if conflict:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Código de estación duplicado.")
        station.code = payload.code.upper()

    for field in ("name", "description", "location_name", "latitude", "longitude", "elevation_msnm", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            setattr(station, field, val)

    db.commit()
    db.refresh(station)
    return station


@router.patch("/{station_id}/status", response_model=StationOut)
def toggle_station_status(
    station_id: str,
    payload: StationStatusPatch,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> Station:
    """RF-03.6: Activar o desactivar estaciones de monitoreo."""
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada.")
    station.is_active = payload.is_active
    db.commit()
    db.refresh(station)
    return station


@router.get("/{station_id}/history", response_model=StationHistoryOut)
def get_station_history(
    station_id: str,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> StationHistoryOut:
    """RF-03.5: Consultar el historial de información (contaminantes + clima) de cada estación."""
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada.")

    measurements = (
        db.query(Measurement)
        .filter(Measurement.station_id == station_id)
        .order_by(Measurement.measured_at.desc())
        .limit(limit)
        .all()
    )
    weather = (
        db.query(WeatherObservation)
        .filter(WeatherObservation.station_id == station_id)
        .order_by(WeatherObservation.observed_at.desc())
        .limit(limit)
        .all()
    )
    return StationHistoryOut(
        station=StationOut.model_validate(station),
        measurements=[MeasurementSummaryOut.model_validate(m) for m in measurements],
        weather_observations=[WeatherSummaryOut.model_validate(w) for w in weather],
    )


@router.delete("/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_station(
    station_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> None:
    station = db.query(Station).filter(Station.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada.")
    db.delete(station)
    db.commit()
