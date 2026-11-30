from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.db.models import Measurement, PollutantConfig, Station, User
from app.db.session import get_db
from app.routers.maps import _compute_spatial_map
from app.schemas.measurement import normalize_pollutant
from app.services.interpolation import classify_value

router = APIRouter(prefix="/analytics", tags=["RF-07 y RF-08: Zonas Críticas y Análisis Temporal"])


def _bucket_key(dt: datetime, granularity: Literal["day", "week", "month", "year"]) -> str:
    d = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if granularity == "day":
        return d.strftime("%Y-%m-%d")
    if granularity == "week":
        iso_year, iso_week, _ = d.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if granularity == "month":
        return d.strftime("%Y-%m")
    return d.strftime("%Y")


@router.get("/critical-zones")
def get_critical_zones_and_station_ranking(
    pollutant: str = Query(default="PM2.5"),
    method: Literal["idw", "kriging"] = Query(default="idw"),
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    RF-07.1 a RF-07.6:
    Identifica las estaciones con mayores registros, estadísticas máx/mín/promedio,
    clasificación por umbrales y zonas espaciales críticas.
    """
    try:
        norm_p = normalize_pollutant(pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == norm_p).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Configuración de contaminante no encontrada.")

    q = db.query(Measurement).join(Station).filter(Measurement.pollutant == norm_p)
    if from_dt:
        q = q.filter(Measurement.measured_at >= from_dt)
    if to_dt:
        q = q.filter(Measurement.measured_at <= to_dt)

    rows = q.all()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No hay registros para {norm_p} en el periodo indicado.")

    by_station: dict[str, list[Measurement]] = defaultdict(list)
    for m in rows:
        by_station[m.station_id].append(m)

    station_ranking: list[dict[str, Any]] = []
    all_vals = [m.value for m in rows]

    for st_id, m_list in by_station.items():
        st = m_list[0].station
        vals = [m.value for m in m_list]
        max_v = round(max(vals), 2)
        min_v = round(min(vals), 2)
        avg_v = round(sum(vals) / len(vals), 2)
        exceedances = sum(1 for v in vals if v >= cfg.unhealthy_threshold)
        cls_meta = classify_value(max_v, cfg)
        station_ranking.append(
            {
                "station_id": st_id,
                "station_code": st.code if st else None,
                "station_name": st.name if st else None,
                "latitude": st.latitude if st else None,
                "longitude": st.longitude if st else None,
                "sample_count": len(vals),
                "min_value": min_v,
                "avg_value": avg_v,
                "max_value": max_v,
                "exceedances_count": exceedances,
                "peak_classification": cls_meta,
            }
        )

    station_ranking.sort(key=lambda item: item["max_value"], reverse=True)

    spatial = _compute_spatial_map(
        db=db,
        pollutant_raw=norm_p,
        method=method,
        timestamp=to_dt,
        grid_size=20,
        idw_power=2.0,
        include_3d_overlay=False,
    )["response"]

    return {
        "pollutant": norm_p,
        "unit": cfg.default_unit,
        "thresholds": {
            "moderate": cfg.moderate_threshold,
            "unhealthy": cfg.unhealthy_threshold,
            "critical": cfg.critical_threshold,
        },
        "global_statistics": {
            "total_measurements": len(all_vals),
            "min_concentration": round(min(all_vals), 2),
            "max_concentration": round(max(all_vals), 2),
            "avg_concentration": round(sum(all_vals) / len(all_vals), 2),
        },
        "top_polluted_stations": station_ranking,
        "peak_spatial_hotspot": spatial["peak_hotspot"],
        "critical_spatial_zones": spatial["critical_zones"],
        "heatmap_points": spatial["heatmap_points"],
    }


@router.get("/temporal")
def get_temporal_aggregation(
    pollutant: str = Query(default="PM2.5"),
    granularity: Literal["day", "week", "month", "year"] = Query(default="day"),
    station_id: str | None = Query(default=None),
    station_code: str | None = Query(default=None),
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """RF-08.1: Consultar mediciones agrupadas por día, semana, mes o año."""
    try:
        norm_p = normalize_pollutant(pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == norm_p).first()
    q = db.query(Measurement).join(Station).filter(Measurement.pollutant == norm_p)
    if station_id:
        q = q.filter(Measurement.station_id == station_id)
    if station_code:
        q = q.filter(Station.code == station_code.strip().upper())
    if from_dt:
        q = q.filter(Measurement.measured_at >= from_dt)
    if to_dt:
        q = q.filter(Measurement.measured_at <= to_dt)

    rows = q.order_by(Measurement.measured_at.asc()).all()
    buckets: dict[str, list[float]] = defaultdict(list)
    for m in rows:
        buckets[_bucket_key(m.measured_at, granularity)].append(m.value)

    series = [
        {
            "period": period,
            "sample_count": len(vals),
            "min": round(min(vals), 2),
            "max": round(max(vals), 2),
            "avg": round(sum(vals) / len(vals), 2),
        }
        for period, vals in sorted(buckets.items())
    ]

    return {
        "pollutant": norm_p,
        "unit": cfg.default_unit if cfg else "ug/m3",
        "granularity": granularity,
        "series": series,
    }


@router.get("/compare")
def compare_dates(
    pollutant: str = Query(default="PM2.5"),
    dates: str | None = Query(
        default=None,
        description="Dos o más fechas YYYY-MM-DD separadas por coma (ej. 2026-11-27,2026-11-30). Si se omite, compara la primera y última fecha con datos.",
    ),
    station_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """RF-08.2: Comparar concentraciones de contaminantes entre dos o más fechas."""
    try:
        norm_p = normalize_pollutant(pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == norm_p).first()

    parsed_dates: list[date] = []
    if dates:
        for token in dates.split(","):
            tok = token.strip()
            if tok:
                try:
                    parsed_dates.append(date.fromisoformat(tok[:10]))
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=f"Fecha inválida '{tok}'. Usa YYYY-MM-DD.") from exc
        if len(parsed_dates) < 2:
            raise HTTPException(status_code=422, detail="Proporciona al menos 2 fechas para comparar.")
    else:
        all_rows = (
            db.query(Measurement)
            .filter(Measurement.pollutant == norm_p)
            .order_by(Measurement.measured_at.asc())
            .all()
        )
        distinct_days = sorted(
            {
                (m.measured_at.astimezone(timezone.utc) if m.measured_at.tzinfo else m.measured_at).date()
                for m in all_rows
            }
        )
        if len(distinct_days) >= 2:
            parsed_dates = [distinct_days[0], distinct_days[-1]]
        elif len(distinct_days) == 1:
            parsed_dates = [distinct_days[0] - timedelta(days=1), distinct_days[0]]
        else:
            raise HTTPException(status_code=404, detail=f"Sin datos registrados para {norm_p}.")

    date_summaries: list[dict[str, Any]] = []
    per_station_matrix: dict[str, dict[str, Any]] = {}

    for d in parsed_dates:
        start_dt = datetime.combine(d, time.min, tzinfo=timezone.utc)
        end_dt = datetime.combine(d, time.max, tzinfo=timezone.utc)
        q = db.query(Measurement).join(Station).filter(
            Measurement.pollutant == norm_p,
            Measurement.measured_at >= start_dt,
            Measurement.measured_at <= end_dt,
        )
        if station_id:
            q = q.filter(Measurement.station_id == station_id)

        day_rows = q.all()
        day_vals = [m.value for m in day_rows]
        d_str = d.isoformat()

        date_summaries.append(
            {
                "date": d_str,
                "sample_count": len(day_vals),
                "min": round(min(day_vals), 2) if day_vals else None,
                "max": round(max(day_vals), 2) if day_vals else None,
                "avg": round(sum(day_vals) / len(day_vals), 2) if day_vals else None,
            }
        )

        st_buckets: dict[str, list[Measurement]] = defaultdict(list)
        for m in day_rows:
            st_buckets[m.station_id].append(m)

        for st_id, m_list in st_buckets.items():
            st = m_list[0].station
            entry = per_station_matrix.setdefault(
                st_id,
                {
                    "station_id": st_id,
                    "station_code": st.code if st else None,
                    "station_name": st.name if st else None,
                    "values_by_date": {},
                },
            )
            avg_st = round(sum(x.value for x in m_list) / len(m_list), 2)
            entry["values_by_date"][d_str] = avg_st

    first_date = parsed_dates[0].isoformat()
    last_date = parsed_dates[-1].isoformat()
    station_comparisons: list[dict[str, Any]] = []

    for st_entry in per_station_matrix.values():
        v0 = st_entry["values_by_date"].get(first_date)
        v1 = st_entry["values_by_date"].get(last_date)
        delta = round(v1 - v0, 2) if (v0 is not None and v1 is not None) else None
        pct = round(((v1 - v0) / v0) * 100.0, 2) if (v0 not in (None, 0) and v1 is not None) else None
        station_comparisons.append(
            {
                **st_entry,
                "delta_first_to_last": delta,
                "percent_change_first_to_last": pct,
            }
        )

    first_avg = date_summaries[0]["avg"]
    last_avg = date_summaries[-1]["avg"]
    overall_delta = round(last_avg - first_avg, 2) if (first_avg is not None and last_avg is not None) else None
    overall_pct = (
        round(((last_avg - first_avg) / first_avg) * 100.0, 2)
        if (first_avg not in (None, 0) and last_avg is not None)
        else None
    )

    return {
        "pollutant": norm_p,
        "unit": cfg.default_unit if cfg else "ug/m3",
        "compared_dates": [d.isoformat() for d in parsed_dates],
        "overall_change_first_to_last": {
            "from_date": first_date,
            "to_date": last_date,
            "delta_avg": overall_delta,
            "percent_change": overall_pct,
        },
        "date_summaries": date_summaries,
        "station_comparisons": station_comparisons,
    }
