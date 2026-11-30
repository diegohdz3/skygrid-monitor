import csv
import io
import math
from datetime import datetime, timedelta, timezone
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_roles
from app.db.models import Measurement, Station, User, WeatherObservation
from app.db.session import get_db
from app.routers.measurements import _parse_iso_dt, _resolve_station
from app.schemas.measurement import normalize_pollutant
from app.schemas.weather import (
    CARDINAL_TO_DEG,
    WeatherCreate,
    WeatherOut,
    WeatherUpdate,
    deg_to_cardinal,
    normalize_cardinal,
)

router = APIRouter(prefix="/weather", tags=["RF-05: Variables Meteorológicas"])


def _to_weather_out(w: WeatherObservation, station: Station | None = None) -> WeatherOut:
    st = station or w.station
    return WeatherOut(
        id=w.id,
        station_id=w.station_id,
        station_code=st.code if st else None,
        station_name=st.name if st else None,
        temperature_c=w.temperature_c,
        wind_speed=w.wind_speed,
        wind_speed_unit=w.wind_speed_unit,
        wind_direction_deg=w.wind_direction_deg,
        wind_direction_cardinal=w.wind_direction_cardinal,
        observed_at=w.observed_at,
        created_at=w.created_at,
    )


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return round(num / (den_x * den_y), 4)


@router.get("", response_model=list[WeatherOut])
def list_weather_observations(
    station_id: str | None = Query(default=None),
    station_code: str | None = Query(default=None),
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=200, ge=1, le=5000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[WeatherOut]:
    """RF-05.6: Consultar el historial meteorológico."""
    query = db.query(WeatherObservation).join(Station)
    if station_id:
        query = query.filter(WeatherObservation.station_id == station_id)
    if station_code:
        query = query.filter(Station.code == station_code.strip().upper())
    if from_dt:
        query = query.filter(WeatherObservation.observed_at >= from_dt)
    if to_dt:
        query = query.filter(WeatherObservation.observed_at <= to_dt)

    rows = query.order_by(WeatherObservation.observed_at.desc()).limit(limit).all()
    return [_to_weather_out(w) for w in rows]


@router.post("", response_model=WeatherOut, status_code=status.HTTP_201_CREATED)
def create_weather_observation(
    payload: WeatherCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> WeatherOut:
    station = _resolve_station(db, payload.station_id, payload.station_code)
    assert payload.wind_direction_deg is not None
    assert payload.wind_direction_cardinal is not None

    dt = payload.observed_at if payload.observed_at.tzinfo else payload.observed_at.replace(tzinfo=timezone.utc)
    obs = WeatherObservation(
        station_id=station.id,
        temperature_c=payload.temperature_c,
        wind_speed=payload.wind_speed,
        wind_speed_unit=payload.wind_speed_unit,
        wind_direction_deg=payload.wind_direction_deg,
        wind_direction_cardinal=payload.wind_direction_cardinal,
        observed_at=dt,
    )
    db.add(obs)
    db.commit()
    db.refresh(obs)
    return _to_weather_out(obs, station)


@router.put("/{weather_id}", response_model=WeatherOut)
def update_weather_observation(
    weather_id: str,
    payload: WeatherUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> WeatherOut:
    obs = db.query(WeatherObservation).filter(WeatherObservation.id == weather_id).first()
    if not obs:
        raise HTTPException(status_code=404, detail="Observación meteorológica no encontrada.")

    if payload.temperature_c is not None:
        obs.temperature_c = payload.temperature_c
    if payload.wind_speed is not None:
        obs.wind_speed = payload.wind_speed
    if payload.wind_speed_unit is not None:
        obs.wind_speed_unit = payload.wind_speed_unit

    if payload.wind_direction_deg is not None:
        obs.wind_direction_deg = payload.wind_direction_deg
        obs.wind_direction_cardinal = (
            normalize_cardinal(payload.wind_direction_cardinal)
            if payload.wind_direction_cardinal
            else deg_to_cardinal(payload.wind_direction_deg)
        )
    elif payload.wind_direction_cardinal is not None:
        card = normalize_cardinal(payload.wind_direction_cardinal)
        obs.wind_direction_cardinal = card
        obs.wind_direction_deg = CARDINAL_TO_DEG[card]

    if payload.observed_at is not None:
        obs.observed_at = (
            payload.observed_at
            if payload.observed_at.tzinfo
            else payload.observed_at.replace(tzinfo=timezone.utc)
        )

    db.commit()
    db.refresh(obs)
    return _to_weather_out(obs)


@router.delete("/{weather_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_weather_observation(
    weather_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> None:
    obs = db.query(WeatherObservation).filter(WeatherObservation.id == weather_id).first()
    if not obs:
        raise HTTPException(status_code=404, detail="Observación meteorológica no encontrada.")
    db.delete(obs)
    db.commit()


@router.post("/import")
async def import_weather_observations(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico")),
) -> dict[str, Any]:
    """Importación masiva CSV o Excel de variables meteorológicas."""
    filename = (file.filename or "").lower()
    raw_bytes = await file.read()

    stations_by_id = {s.id: s for s in db.query(Station).all()}
    stations_by_code = {s.code.upper(): s for s in stations_by_id.values()}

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
            station = stations_by_id.get(str(st_id)) if st_id else None
            if not station and st_code:
                station = stations_by_code.get(str(st_code).strip().upper())
            if not station:
                raise ValueError(f"Estación no encontrada ('{st_code or st_id}').")

            temp_raw = norm.get("temperature_c") if norm.get("temperature_c") not in (None, "") else norm.get("temperatura")
            temp_c = float(temp_raw)
            if not (-60.0 <= temp_c <= 65.0):
                raise ValueError(f"Temperatura fuera de rango (-60 a 65 °C): {temp_c}")

            ws_raw = norm.get("wind_speed") if norm.get("wind_speed") not in (None, "") else norm.get("velocidad_viento")
            wind_speed = float(ws_raw)
            if not (0.0 <= wind_speed <= 150.0):
                raise ValueError(f"Velocidad de viento fuera de rango: {wind_speed}")

            unit_raw = str(norm.get("wind_speed_unit") or norm.get("unidad_viento") or "m/s").strip().lower()
            if unit_raw not in ("m/s", "km/h"):
                raise ValueError(f"Unidad de viento inválida '{unit_raw}' (usa 'm/s' o 'km/h').")

            deg_raw = norm.get("wind_direction_deg") if norm.get("wind_direction_deg") not in (None, "") else norm.get("direccion_grados")
            card_raw = norm.get("wind_direction_cardinal") or norm.get("direccion_cardinal")

            if deg_raw not in (None, ""):
                deg = float(deg_raw)
                if not (0.0 <= deg <= 360.0):
                    raise ValueError(f"Dirección del viento fuera de 0-360°: {deg}")
                card = normalize_cardinal(str(card_raw)) if card_raw else deg_to_cardinal(deg)
            elif card_raw:
                card = normalize_cardinal(str(card_raw))
                deg = CARDINAL_TO_DEG[card]
            else:
                raise ValueError("Falta dirección del viento en grados o punto cardinal.")

            dt_raw = norm.get("observed_at") or norm.get("fecha_hora") or norm.get("timestamp")
            dt = _parse_iso_dt(dt_raw)

            db.add(
                WeatherObservation(
                    station_id=station.id,
                    temperature_c=temp_c,
                    wind_speed=wind_speed,
                    wind_speed_unit=unit_raw,
                    wind_direction_deg=deg,
                    wind_direction_cardinal=card,
                    observed_at=dt,
                )
            )
            imported += 1
        except Exception as exc:
            errors.append({"row": row_num, "error": str(exc)})

    db.commit()
    return {"imported_count": imported, "error_count": len(errors), "errors": errors}


@router.get("/correlation")
def correlate_weather_and_pollutants(
    pollutant: str = Query(default="PM2.5"),
    station_id: str | None = Query(default=None),
    tolerance_minutes: int = Query(default=60, ge=5, le=720),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """RF-05.7: Relacionar variables meteorológicas con concentraciones de contaminantes."""
    try:
        norm_p = normalize_pollutant(pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    m_query = db.query(Measurement).join(Station).filter(Measurement.pollutant == norm_p)
    w_query = db.query(WeatherObservation)
    if station_id:
        m_query = m_query.filter(Measurement.station_id == station_id)
        w_query = w_query.filter(WeatherObservation.station_id == station_id)

    measurements = m_query.order_by(Measurement.measured_at.asc()).all()
    weather_list = w_query.order_by(WeatherObservation.observed_at.asc()).all()

    weather_by_station: dict[str, list[WeatherObservation]] = {}
    for w in weather_list:
        weather_by_station.setdefault(w.station_id, []).append(w)

    max_delta = timedelta(minutes=tolerance_minutes)
    paired_records: list[dict[str, Any]] = []

    for m in measurements:
        candidates = weather_by_station.get(m.station_id, [])
        if not candidates:
            continue
        m_dt = m.measured_at if m.measured_at.tzinfo else m.measured_at.replace(tzinfo=timezone.utc)
        best_w = None
        best_diff = None
        for w in candidates:
            w_dt = w.observed_at if w.observed_at.tzinfo else w.observed_at.replace(tzinfo=timezone.utc)
            diff = abs(m_dt - w_dt)
            if diff <= max_delta and (best_diff is None or diff < best_diff):
                best_diff = diff
                best_w = w
        if best_w is not None:
            wind_ms = best_w.wind_speed / 3.6 if best_w.wind_speed_unit == "km/h" else best_w.wind_speed
            paired_records.append(
                {
                    "station_id": m.station_id,
                    "station_code": m.station.code if m.station else None,
                    "measured_at": m_dt.isoformat(),
                    "pollutant": norm_p,
                    "concentration": m.value,
                    "unit": m.unit,
                    "temperature_c": best_w.temperature_c,
                    "wind_speed_ms": round(wind_ms, 3),
                    "wind_direction_deg": best_w.wind_direction_deg,
                    "wind_direction_cardinal": best_w.wind_direction_cardinal,
                }
            )

    concs = [p["concentration"] for p in paired_records]
    temps = [p["temperature_c"] for p in paired_records]
    winds = [p["wind_speed_ms"] for p in paired_records]

    return {
        "pollutant": norm_p,
        "paired_count": len(paired_records),
        "correlations": {
            "pearson_temperature_vs_concentration": _pearson(temps, concs),
            "pearson_wind_speed_vs_concentration": _pearson(winds, concs),
        },
        "records": paired_records,
    }
