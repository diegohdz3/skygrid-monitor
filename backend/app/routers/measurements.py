import csv
import io
from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_roles
from app.db.models import Measurement, PollutantConfig, Station, User
from app.db.session import get_db
from app.schemas.measurement import (
    MeasurementCreate,
    MeasurementOut,
    MeasurementUpdate,
    PollutantConfigOut,
    PollutantConfigUpdate,
    normalize_pollutant,
    normalize_unit,
)

router = APIRouter(prefix="/measurements", tags=["RF-04: Contaminantes Atmosféricos"])


def _resolve_station(db: Session, station_id: str | None, station_code: str | None) -> Station:
    station: Station | None = None
    if station_id:
        station = db.query(Station).filter(Station.id == station_id).first()
    elif station_code:
        station = db.query(Station).filter(Station.code == station_code.strip().upper()).first()
    if not station:
        ref = station_id or station_code
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Estación de monitoreo no encontrada ('{ref}').",
        )
    return station


def _validate_range(db: Session, pollutant: str, value: float) -> PollutantConfig:
    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == pollutant).first()
    if not cfg:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No existe configuración de rango para '{pollutant}'.",
        )
    if not (cfg.min_valid <= value <= cfg.max_valid):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Valor {value} fuera del rango permitido para {pollutant} "
                f"([{cfg.min_valid}, {cfg.max_valid}] {cfg.default_unit})."
            ),
        )
    return cfg


def _to_out(m: Measurement, station: Station | None = None) -> MeasurementOut:
    st = station or m.station
    return MeasurementOut(
        id=m.id,
        station_id=m.station_id,
        station_code=st.code if st else None,
        station_name=st.name if st else None,
        pollutant=m.pollutant,
        value=m.value,
        unit=m.unit,
        measured_at=m.measured_at,
        created_at=m.created_at,
    )


def _parse_iso_dt(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@router.get("/configs", response_model=list[PollutantConfigOut])
def list_pollutant_configs(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[PollutantConfig]:
    """RF-04.10 y RF-07.2: Consultar rangos válidos y umbrales configurables por contaminante."""
    return db.query(PollutantConfig).order_by(PollutantConfig.pollutant.asc()).all()


@router.put("/configs/{pollutant}", response_model=PollutantConfigOut)
def update_pollutant_config(
    pollutant: str,
    payload: PollutantConfigUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> PollutantConfig:
    """RF-04.10 y RF-07.2: Configurar rangos válidos y umbrales (solo admin)."""
    norm_pollutant = normalize_pollutant(pollutant)
    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == norm_pollutant).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Configuración de contaminante no encontrada.")

    for field in (
        "default_unit",
        "min_valid",
        "max_valid",
        "moderate_threshold",
        "unhealthy_threshold",
        "critical_threshold",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(cfg, field, val)

    if cfg.min_valid >= cfg.max_valid:
        raise HTTPException(status_code=422, detail="'min_valid' debe ser menor que 'max_valid'.")

    db.commit()
    db.refresh(cfg)
    return cfg


@router.get("", response_model=list[MeasurementOut])
def list_measurements(
    station_id: str | None = Query(default=None),
    station_code: str | None = Query(default=None),
    pollutant: str | None = Query(default=None),
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=200, ge=1, le=5000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MeasurementOut]:
    query = db.query(Measurement).join(Station)
    if station_id:
        query = query.filter(Measurement.station_id == station_id)
    if station_code:
        query = query.filter(Station.code == station_code.strip().upper())
    if pollutant:
        try:
            norm_p = normalize_pollutant(pollutant)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        query = query.filter(Measurement.pollutant == norm_p)
    if from_dt:
        query = query.filter(Measurement.measured_at >= from_dt)
    if to_dt:
        query = query.filter(Measurement.measured_at <= to_dt)

    rows = query.order_by(Measurement.measured_at.desc()).limit(limit).all()
    return [_to_out(m) for m in rows]


@router.post("", response_model=MeasurementOut, status_code=status.HTTP_201_CREATED)
def create_measurement(
    payload: MeasurementCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> MeasurementOut:
    station = _resolve_station(db, payload.station_id, payload.station_code)
    _validate_range(db, payload.pollutant, payload.value)

    dt = payload.measured_at if payload.measured_at.tzinfo else payload.measured_at.replace(tzinfo=timezone.utc)
    m = Measurement(
        station_id=station.id,
        pollutant=payload.pollutant,
        value=payload.value,
        unit=payload.unit,
        measured_at=dt,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return _to_out(m, station)


@router.put("/{measurement_id}", response_model=MeasurementOut)
def update_measurement(
    measurement_id: str,
    payload: MeasurementUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> MeasurementOut:
    """RF-04.9: Editar y corregir registros de mediciones."""
    m = db.query(Measurement).filter(Measurement.id == measurement_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Medición no encontrada.")

    new_pollutant = payload.pollutant if payload.pollutant is not None else m.pollutant
    new_value = payload.value if payload.value is not None else m.value
    _validate_range(db, new_pollutant, new_value)

    m.pollutant = new_pollutant
    m.value = new_value
    if payload.unit is not None:
        m.unit = payload.unit
    if payload.measured_at is not None:
        m.measured_at = (
            payload.measured_at
            if payload.measured_at.tzinfo
            else payload.measured_at.replace(tzinfo=timezone.utc)
        )

    db.commit()
    db.refresh(m)
    return _to_out(m)


@router.delete("/{measurement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_measurement(
    measurement_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> None:
    m = db.query(Measurement).filter(Measurement.id == measurement_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Medición no encontrada.")
    db.delete(m)
    db.commit()


@router.post("/import")
async def import_measurements(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> dict[str, Any]:
    """RF-04.8 y RF-04.10: Importar mediciones desde CSV o Excel (.xlsx) validando rangos."""
    filename = (file.filename or "").lower()
    raw_bytes = await file.read()

    stations_by_id = {s.id: s for s in db.query(Station).all()}
    stations_by_code = {s.code.upper(): s for s in stations_by_id.values()}
    configs_map = {c.pollutant: c for c in db.query(PollutantConfig).all()}

    raw_rows: list[tuple[int, dict[str, Any]]] = []
    if filename.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        for idx, row in enumerate(reader, start=2):
            norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            raw_rows.append((idx, norm))
    elif filename.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers_raw = next(rows_iter, None)
        if not headers_raw:
            raise HTTPException(status_code=400, detail="El archivo Excel está vacío.")
        headers = [str(h).strip().lower() if h is not None else "" for h in headers_raw]
        for idx, values in enumerate(rows_iter, start=2):
            raw_rows.append((idx, dict(zip(headers, values))))
    else:
        raise HTTPException(status_code=400, detail="Formato no soportado. Usa .csv o .xlsx.")

    imported = 0
    errors: list[dict[str, Any]] = []

    for row_num, norm in raw_rows:
        try:
            st_id = norm.get("station_id")
            st_code = norm.get("station_code") or norm.get("codigo_estacion") or norm.get("estacion")
            station = None
            if st_id and str(st_id) in stations_by_id:
                station = stations_by_id[str(st_id)]
            elif st_code:
                station = stations_by_code.get(str(st_code).strip().upper())
            if not station:
                raise ValueError(f"Estación no encontrada ('{st_code or st_id}').")

            pollutant_raw = norm.get("pollutant") or norm.get("contaminante")
            if not pollutant_raw:
                raise ValueError("Falta columna 'pollutant' / 'contaminante'.")
            pollutant = normalize_pollutant(str(pollutant_raw))

            val_raw = norm.get("value") if norm.get("value") not in (None, "") else norm.get("valor")
            if val_raw in (None, ""):
                raise ValueError("Falta valor numérico de concentración.")
            val = float(val_raw)

            cfg = configs_map.get(pollutant)
            if not cfg or not (cfg.min_valid <= val <= cfg.max_valid):
                raise ValueError(
                    f"Valor {val} fuera de rango [{cfg.min_valid if cfg else 0}, {cfg.max_valid if cfg else '?'}] para {pollutant}."
                )

            unit_raw = norm.get("unit") or norm.get("unidad") or cfg.default_unit
            unit = normalize_unit(str(unit_raw))

            dt_raw = norm.get("measured_at") or norm.get("fecha_hora") or norm.get("timestamp") or norm.get("fecha")
            if not dt_raw:
                raise ValueError("Falta fecha/hora ('measured_at' o 'fecha_hora').")
            dt = _parse_iso_dt(dt_raw)

            db.add(
                Measurement(
                    station_id=station.id,
                    pollutant=pollutant,
                    value=val,
                    unit=unit,
                    measured_at=dt,
                )
            )
            imported += 1
        except Exception as exc:
            errors.append({"row": row_num, "error": str(exc)})

    db.commit()
    return {"imported_count": imported, "error_count": len(errors), "errors": errors}
