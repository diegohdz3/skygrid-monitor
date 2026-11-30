import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.db.models import Measurement, PollutantConfig, Station, User, WeatherObservation
from app.db.session import get_db
from app.routers.analytics import get_critical_zones_and_station_ranking
from app.schemas.measurement import normalize_pollutant
from app.services.interpolation import classify_value, render_tabular_report_pdf

router = APIRouter(prefix="/reports", tags=["RF-09: Generación de Reportes"])


def _csv_response(filename: str, headers: list[str], rows: list[list[Any]]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _pdf_response(filename: str, title: str, subtitle: str, headers: list[str], rows: list[list[Any]]) -> Response:
    str_rows = [[str(cell) if cell is not None else "-" for cell in row] for row in rows]
    pdf_bytes = render_tabular_report_pdf(title=title, subtitle=subtitle, headers=headers, rows=str_rows)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/by-pollutant")
def report_by_pollutant(
    pollutant: str = Query(default="PM2.5"),
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    export_format: Literal["json", "csv", "pdf"] = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Any:
    """RF-09.1: Generar reportes de concentraciones por contaminante (JSON, CSV o PDF)."""
    try:
        norm_p = normalize_pollutant(pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == norm_p).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")

    q = db.query(Measurement).join(Station).filter(Measurement.pollutant == norm_p)
    if from_dt:
        q = q.filter(Measurement.measured_at >= from_dt)
    if to_dt:
        q = q.filter(Measurement.measured_at <= to_dt)

    measurements = q.order_by(Measurement.measured_at.desc()).all()
    by_st: dict[str, list[Measurement]] = defaultdict(list)
    for m in measurements:
        by_st[m.station_id].append(m)

    summary_rows: list[dict[str, Any]] = []
    for st_id, m_list in by_st.items():
        st = m_list[0].station
        vals = [x.value for x in m_list]
        max_v = round(max(vals), 2)
        min_v = round(min(vals), 2)
        avg_v = round(sum(vals) / len(vals), 2)
        cls_meta = classify_value(avg_v, cfg)
        summary_rows.append(
            {
                "station_code": st.code if st else st_id,
                "station_name": st.name if st else "Desconocida",
                "samples": len(vals),
                "min": min_v,
                "avg": avg_v,
                "max": max_v,
                "unit": cfg.default_unit,
                "avg_level": cls_meta["label"],
            }
        )
    summary_rows.sort(key=lambda r: r["max"], reverse=True)

    safe_p = norm_p.replace(".", "_")
    headers = ["Código", "Estación", "Muestras", "Mín", "Promedio", "Máx", "Unidad", "Clasificación Promedio"]
    tabular = [
        [r["station_code"], r["station_name"], r["samples"], r["min"], r["avg"], r["max"], r["unit"], r["avg_level"]]
        for r in summary_rows
    ]

    if export_format == "csv":
        return _csv_response(f"reporte_{safe_p}.csv", headers, tabular)
    if export_format == "pdf":
        return _pdf_response(
            filename=f"reporte_{safe_p}.pdf",
            title=f"Reporte Ambiental por Contaminante: {norm_p}",
            subtitle=f"Generado el {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Total mediciones: {len(measurements)}",
            headers=headers,
            rows=tabular,
        )

    return {
        "report_type": "by_pollutant",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pollutant": norm_p,
        "unit": cfg.default_unit,
        "total_measurements": len(measurements),
        "stations_summary": summary_rows,
    }


@router.get("/by-station/{station_ref}")
def report_by_station(
    station_ref: str,
    from_dt: datetime | None = Query(default=None, alias="from"),
    to_dt: datetime | None = Query(default=None, alias="to"),
    export_format: Literal["json", "csv", "pdf"] = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Any:
    """RF-09.2: Generar reportes por estación de monitoreo (acepta ID o código como EST-CEN-01)."""
    station = db.query(Station).filter(Station.id == station_ref).first()
    if not station:
        station = db.query(Station).filter(Station.code == station_ref.strip().upper()).first()
    if not station:
        raise HTTPException(status_code=404, detail=f"Estación '{station_ref}' no encontrada.")

    configs = {c.pollutant: c for c in db.query(PollutantConfig).all()}
    mq = db.query(Measurement).filter(Measurement.station_id == station.id)
    wq = db.query(WeatherObservation).filter(WeatherObservation.station_id == station.id)
    if from_dt:
        mq = mq.filter(Measurement.measured_at >= from_dt)
        wq = wq.filter(WeatherObservation.observed_at >= from_dt)
    if to_dt:
        mq = mq.filter(Measurement.measured_at <= to_dt)
        wq = wq.filter(WeatherObservation.observed_at <= to_dt)

    m_rows = mq.all()
    w_rows = wq.all()

    by_pol: dict[str, list[Measurement]] = defaultdict(list)
    for m in m_rows:
        by_pol[m.pollutant].append(m)

    pollutant_breakdown: list[dict[str, Any]] = []
    for pol, plist in sorted(by_pol.items()):
        vals = [x.value for x in plist]
        cfg = configs.get(pol)
        avg_v = round(sum(vals) / len(vals), 2)
        max_v = round(max(vals), 2)
        min_v = round(min(vals), 2)
        unit = plist[0].unit
        lvl = classify_value(avg_v, cfg)["label"] if cfg else "N/A"
        pollutant_breakdown.append(
            {
                "pollutant": pol,
                "samples": len(vals),
                "min": min_v,
                "avg": avg_v,
                "max": max_v,
                "unit": unit,
                "status": lvl,
            }
        )

    weather_summary = None
    if w_rows:
        temps = [w.temperature_c for w in w_rows]
        winds = [w.wind_speed / 3.6 if w.wind_speed_unit == "km/h" else w.wind_speed for w in w_rows]
        weather_summary = {
            "observations_count": len(w_rows),
            "avg_temperature_c": round(sum(temps) / len(temps), 2),
            "avg_wind_speed_ms": round(sum(winds) / len(winds), 2),
        }

    headers = ["Contaminante", "Muestras", "Mín", "Promedio", "Máx", "Unidad", "Estado Promedio"]
    tabular = [
        [p["pollutant"], p["samples"], p["min"], p["avg"], p["max"], p["unit"], p["status"]]
        for p in pollutant_breakdown
    ]

    if export_format == "csv":
        return _csv_response(f"reporte_estacion_{station.code}.csv", headers, tabular)
    if export_format == "pdf":
        meteo_txt = (
            f" | Temp prom: {weather_summary['avg_temperature_c']} °C, Viento prom: {weather_summary['avg_wind_speed_ms']} m/s"
            if weather_summary
            else ""
        )
        return _pdf_response(
            filename=f"reporte_estacion_{station.code}.pdf",
            title=f"Reporte de Estación: {station.code} - {station.name}",
            subtitle=f"Ubicación: ({station.latitude}, {station.longitude}), {station.elevation_msnm} m.s.n.m.{meteo_txt}",
            headers=headers,
            rows=tabular,
        )

    return {
        "report_type": "by_station",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "station": {
            "id": station.id,
            "code": station.code,
            "name": station.name,
            "location_name": station.location_name,
            "latitude": station.latitude,
            "longitude": station.longitude,
            "elevation_msnm": station.elevation_msnm,
            "is_active": station.is_active,
        },
        "pollutants_summary": pollutant_breakdown,
        "weather_summary": weather_summary,
    }


@router.get("/critical-zones")
def report_critical_zones(
    pollutant: str = Query(default="PM2.5"),
    export_format: Literal["json", "csv", "pdf"] = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """RF-07.7: Generar reportes de las zonas con mayor concentración por contaminante."""
    data = get_critical_zones_and_station_ranking(
        pollutant=pollutant,
        method="idw",
        from_dt=None,
        to_dt=None,
        db=db,
        _=current_user,
    )
    zones = data["critical_spatial_zones"]
    headers = ["Latitud", "Longitud", "Valor Estimado", "Unidad", "Nivel de Riesgo"]
    tabular = [
        [z["latitude"], z["longitude"], z["estimated_value"], z["unit"], z["label"]]
        for z in zones[:30]
    ]
    safe_p = data["pollutant"].replace(".", "_")

    if export_format == "csv":
        return _csv_response(f"zonas_criticas_{safe_p}.csv", headers, tabular)
    if export_format == "pdf":
        return _pdf_response(
            filename=f"zonas_criticas_{safe_p}.pdf",
            title=f"Reporte de Zonas de Mayor Concentración - {data['pollutant']}",
            subtitle=(
                f"Máximo medido en estaciones: {data['global_statistics']['max_concentration']} {data['unit']} | "
                f"Celdas críticas detectadas: {len(zones)}"
            ),
            headers=headers,
            rows=tabular,
        )

    return {
        "report_type": "critical_zones",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **data,
    }


@router.get("")
def unified_reports_endpoint(
    report_type: Literal["by_pollutant", "by_station", "critical_zones"] = Query(default="by_pollutant"),
    pollutant: str = Query(default="PM2.5"),
    station_ref: str | None = Query(default=None, description="ID o código de estación para 'by_station'"),
    export_format: Literal["json", "csv", "pdf"] = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Endpoint unificado `/api/v1/reports` compatible con `docs/contrato-api.yaml`."""
    if report_type == "by_station":
        if not station_ref:
            first_st = db.query(Station).order_by(Station.code.asc()).first()
            if not first_st:
                raise HTTPException(status_code=404, detail="No hay estaciones registradas.")
            station_ref = first_st.code
        return report_by_station(
            station_ref=station_ref,
            from_dt=None,
            to_dt=None,
            export_format=export_format,
            db=db,
            _=current_user,
        )
    if report_type == "critical_zones":
        return report_critical_zones(
            pollutant=pollutant,
            export_format=export_format,
            db=db,
            current_user=current_user,
        )
    return report_by_pollutant(
        pollutant=pollutant,
        from_dt=None,
        to_dt=None,
        export_format=export_format,
        db=db,
        _=current_user,
    )
