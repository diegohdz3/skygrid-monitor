from datetime import datetime, timedelta, timezone
from typing import Any, Literal
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.db.models import Measurement, PollutantConfig, Station, TerrainDEM, User
from app.db.session import get_db
from app.schemas.measurement import normalize_pollutant
from app.services.interpolation import (
    COLOR_SCALE,
    classify_value,
    interpolate_idw,
    interpolate_kriging,
    render_map_pdf,
    render_pollution_map_png,
)

router = APIRouter(prefix="/maps", tags=["RF-06 y RF-07: Mapas de Contaminación e Interpolación"])


def _compute_spatial_map(
    db: Session,
    pollutant_raw: str,
    method: Literal["idw", "kriging"],
    timestamp: datetime | None,
    grid_size: int,
    idw_power: float,
    include_3d_overlay: bool,
) -> dict[str, Any]:
    try:
        pollutant = normalize_pollutant(pollutant_raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = db.query(PollutantConfig).filter(PollutantConfig.pollutant == pollutant).first()
    if not cfg:
        raise HTTPException(status_code=404, detail=f"Configuración no encontrada para {pollutant}.")

    stations = db.query(Station).filter(Station.is_active.is_(True)).all()
    if not stations:
        raise HTTPException(status_code=404, detail="No hay estaciones activas registradas.")

    target_dt = None
    if timestamp is not None:
        target_dt = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)

    real_measurements: list[dict[str, Any]] = []
    for st in stations:
        q = db.query(Measurement).filter(
            Measurement.station_id == st.id,
            Measurement.pollutant == pollutant,
        )
        if target_dt is not None:
            window_start = target_dt - timedelta(hours=24)
            window_end = target_dt + timedelta(hours=24)
            candidates = q.filter(
                Measurement.measured_at >= window_start,
                Measurement.measured_at <= window_end,
            ).all()
            chosen = (
                min(
                    candidates,
                    key=lambda m: abs(
                        (m.measured_at if m.measured_at.tzinfo else m.measured_at.replace(tzinfo=timezone.utc))
                        - target_dt
                    ),
                )
                if candidates
                else None
            )
        else:
            chosen = q.order_by(Measurement.measured_at.desc()).first()

        if chosen is not None:
            cls_meta = classify_value(chosen.value, cfg)
            real_measurements.append(
                {
                    "station_id": st.id,
                    "station_code": st.code,
                    "station_name": st.name,
                    "latitude": st.latitude,
                    "longitude": st.longitude,
                    "elevation_msnm": st.elevation_msnm,
                    "pollutant": pollutant,
                    "value": round(chosen.value, 2),
                    "unit": chosen.unit,
                    "measured_at": chosen.measured_at.isoformat(),
                    "is_estimated": False,
                    "data_origin": "real_station_measurement",
                    "classification": cls_meta,
                }
            )

    if not real_measurements:
        raise HTTPException(
            status_code=404,
            detail=f"No existen mediciones de {pollutant} para la fecha/hora seleccionada.",
        )

    dem = db.query(TerrainDEM).order_by(TerrainDEM.created_at.desc()).first()
    obs_lats = np.array([m["latitude"] for m in real_measurements], dtype=float)
    obs_lons = np.array([m["longitude"] for m in real_measurements], dtype=float)
    obs_vals = np.array([m["value"] for m in real_measurements], dtype=float)

    if dem:
        min_lat = min(dem.min_lat, float(np.min(obs_lats)) - 0.005)
        max_lat = max(dem.max_lat, float(np.max(obs_lats)) + 0.005)
        min_lon = min(dem.min_lon, float(np.min(obs_lons)) - 0.005)
        max_lon = max(dem.max_lon, float(np.max(obs_lons)) + 0.005)
    else:
        min_lat, max_lat = float(np.min(obs_lats)) - 0.02, float(np.max(obs_lats)) + 0.02
        min_lon, max_lon = float(np.min(obs_lons)) - 0.02, float(np.max(obs_lons)) + 0.02

    lin_lon = np.linspace(min_lon, max_lon, grid_size)
    lin_lat = np.linspace(min_lat, max_lat, grid_size)
    grid_lons, grid_lats = np.meshgrid(lin_lon, lin_lat)

    variance_grid_list: list[list[float]] | None = None
    if method == "idw":
        est_grid = interpolate_idw(obs_lons, obs_lats, obs_vals, grid_lons, grid_lats, power=idw_power)
    else:
        est_grid, var_grid = interpolate_kriging(obs_lons, obs_lats, obs_vals, grid_lons, grid_lats)
        variance_grid_list = [[round(float(v), 4) for v in row] for row in var_grid]

    est_rounded = [[round(float(v), 2) for v in row] for row in est_grid]
    color_grid: list[list[str]] = []
    heatmap_points: list[dict[str, Any]] = []
    critical_zones: list[dict[str, Any]] = []

    est_min = float(np.min(est_grid))
    est_max = float(np.max(est_grid))
    est_avg = float(np.mean(est_grid))
    norm_denom = max(cfg.critical_threshold, est_max, 1.0)

    hotspot_best: dict[str, Any] | None = None
    for r in range(grid_size):
        row_colors: list[str] = []
        lat_r = float(lin_lat[r])
        for c in range(grid_size):
            lon_c = float(lin_lon[c])
            val = round(float(est_grid[r, c]), 2)
            cls_meta = classify_value(val, cfg)
            row_colors.append(cls_meta["color_hex"])
            intensity = round(min(1.0, max(0.05, val / norm_denom)), 3)
            heatmap_points.append(
                {
                    "latitude": round(lat_r, 5),
                    "longitude": round(lon_c, 5),
                    "value": val,
                    "intensity": intensity,
                    "level": cls_meta["level"],
                    "is_estimated": True,
                }
            )
            cell_info = {
                "latitude": round(lat_r, 5),
                "longitude": round(lon_c, 5),
                "estimated_value": val,
                "unit": cfg.default_unit,
                "level": cls_meta["level"],
                "label": cls_meta["label"],
                "color_hex": cls_meta["color_hex"],
            }
            if hotspot_best is None or val > hotspot_best["estimated_value"]:
                hotspot_best = cell_info
            if cls_meta["level"] in ("unhealthy", "critical"):
                critical_zones.append(cell_info)
        color_grid.append(row_colors)

    critical_zones.sort(key=lambda z: z["estimated_value"], reverse=True)

    # RF-06.8: Superposición exacta sobre la malla 3D del DEM activo
    terrain_3d_overlay: dict[str, Any] | None = None
    if include_3d_overlay and dem is not None:
        dem_lons = np.linspace(dem.min_lon, dem.max_lon, dem.cols)
        dem_lats = np.linspace(dem.min_lat, dem.max_lat, dem.rows)
        d_grid_lons, d_grid_lats = np.meshgrid(dem_lons, dem_lats)
        if method == "idw":
            dem_conc = interpolate_idw(obs_lons, obs_lats, obs_vals, d_grid_lons, d_grid_lats, power=idw_power)
        else:
            dem_conc, _ = interpolate_kriging(obs_lons, obs_lats, obs_vals, d_grid_lons, d_grid_lats)
        dem_colors = [
            [classify_value(float(dem_conc[r, c]), cfg)["color_hex"] for c in range(dem.cols)]
            for r in range(dem.rows)
        ]
        terrain_3d_overlay = {
            "dem_id": dem.id,
            "dem_name": dem.name,
            "rows": dem.rows,
            "cols": dem.cols,
            "bounds": {
                "min_lat": dem.min_lat,
                "max_lat": dem.max_lat,
                "min_lon": dem.min_lon,
                "max_lon": dem.max_lon,
            },
            "elevation_grid": dem.elevation_grid,
            "concentration_grid": [[round(float(v), 2) for v in row] for row in dem_conc],
            "vertex_color_grid": dem_colors,
            "is_estimated": True,
        }

    stats = {
        "real_min": round(float(np.min(obs_vals)), 2),
        "real_max": round(float(np.max(obs_vals)), 2),
        "real_avg": round(float(np.mean(obs_vals)), 2),
        "estimated_min": round(est_min, 2),
        "estimated_max": round(est_max, 2),
        "estimated_avg": round(est_avg, 2),
        "critical_cells_count": len(critical_zones),
    }

    return {
        "_raw_grid_np": est_grid,
        "_cfg": cfg,
        "response": {
            "pollutant": pollutant,
            "unit": cfg.default_unit,
            "method": method,
            "requested_timestamp": target_dt.isoformat() if target_dt else None,
            "distinction_note": (
                "'real_measurements' contiene exclusivamente lecturas directas de estaciones; "
                "'interpolated_surface' contiene estimaciones espaciales calculadas donde no hay sensores."
            ),
            "thresholds": {
                "moderate": cfg.moderate_threshold,
                "unhealthy": cfg.unhealthy_threshold,
                "critical": cfg.critical_threshold,
                "color_scale": COLOR_SCALE,
            },
            "statistics": stats,
            "peak_hotspot": hotspot_best,
            "real_measurements": real_measurements,
            "interpolated_surface": {
                "is_estimated": True,
                "data_origin": "spatial_interpolation",
                "method": method,
                "rows": grid_size,
                "cols": grid_size,
                "bounds": {
                    "min_lat": round(min_lat, 5),
                    "max_lat": round(max_lat, 5),
                    "min_lon": round(min_lon, 5),
                    "max_lon": round(max_lon, 5),
                },
                "latitudes": [round(float(x), 5) for x in lin_lat],
                "longitudes": [round(float(x), 5) for x in lin_lon],
                "concentration_grid": est_rounded,
                "color_grid": color_grid,
                "kriging_variance_grid": variance_grid_list,
            },
            "heatmap_points": heatmap_points,
            "critical_zones": critical_zones[:50],
            "terrain_3d_overlay": terrain_3d_overlay,
        },
    }


@router.get("/interpolation")
def get_pollution_interpolation_map(
    pollutant: str = Query(default="PM2.5"),
    method: Literal["idw", "kriging"] = Query(default="idw"),
    timestamp: datetime | None = Query(default=None, description="Filtrar por fecha/hora ISO (RF-06.6)"),
    grid_size: int = Query(default=20, ge=5, le=80),
    idw_power: float = Query(default=2.0, ge=0.5, le=5.0),
    include_3d_overlay: bool = Query(default=True, description="Incluir malla alineada al DEM 3D (RF-06.8)"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    RF-06.1 a RF-06.8 y RF-07.1 a RF-07.5:
    Genera el mapa espacial de contaminación mediante IDW o Kriging, distinguiendo
    mediciones reales vs. estimaciones, zonas críticas, mapa de calor y superposición 3D.
    """
    result = _compute_spatial_map(
        db=db,
        pollutant_raw=pollutant,
        method=method,
        timestamp=timestamp,
        grid_size=grid_size,
        idw_power=idw_power,
        include_3d_overlay=include_3d_overlay,
    )
    return result["response"]


@router.get("/export")
def export_pollution_map(
    pollutant: str = Query(default="PM2.5"),
    method: Literal["idw", "kriging"] = Query(default="idw"),
    export_format: Literal["png", "pdf"] = Query(default="png", alias="format"),
    timestamp: datetime | None = Query(default=None),
    grid_size: int = Query(default=30, ge=10, le=80),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Response:
    """RF-06.9: Exporta el mapa de contaminación interpolado como imagen PNG o documento PDF."""
    computed = _compute_spatial_map(
        db=db,
        pollutant_raw=pollutant,
        method=method,
        timestamp=timestamp,
        grid_size=grid_size,
        idw_power=2.0,
        include_3d_overlay=False,
    )
    resp_data = computed["response"]
    bounds = resp_data["interpolated_surface"]["bounds"]
    cfg: PollutantConfig = computed["_cfg"]
    grid_np: np.ndarray = computed["_raw_grid_np"]

    png_bytes = render_pollution_map_png(
        grid=grid_np,
        min_lat=bounds["min_lat"],
        max_lat=bounds["max_lat"],
        min_lon=bounds["min_lon"],
        max_lon=bounds["max_lon"],
        stations=resp_data["real_measurements"],
        cfg=cfg,
        pollutant=resp_data["pollutant"],
        method=method,
    )

    safe_pol = resp_data["pollutant"].replace(".", "_")
    if export_format == "png":
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"Content-Disposition": f'attachment; filename="mapa_{safe_pol}_{method}.png"'},
        )

    pdf_bytes = render_map_pdf(
        png_bytes=png_bytes,
        title=f"Mapa de Contaminación - {resp_data['pollutant']} ({method.upper()})",
        stats=resp_data["statistics"],
        stations=resp_data["real_measurements"],
        unit=resp_data["unit"],
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="mapa_{safe_pol}_{method}.pdf"'},
    )
