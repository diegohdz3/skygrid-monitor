import csv
import io
import json
from typing import Any
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from scipy.interpolate import griddata
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_roles
from app.db.models import Measurement, Station, TerrainDEM, User
from app.db.session import get_db
from app.schemas.terrain import TerrainDEMCreate, TerrainDEMSummaryOut

router = APIRouter(prefix="/geo/terrain", tags=["RF-02: Modelos 3D del Terreno (DEM)"])


def _bilinear_elevation(dem: TerrainDEM, lat: float, lon: float) -> float:
    """Interpola la elevación del DEM en una coordenada (lat, lon)."""
    grid = dem.elevation_grid
    rows, cols = dem.rows, dem.cols
    u = (lon - dem.min_lon) / (dem.max_lon - dem.min_lon) if dem.max_lon != dem.min_lon else 0.5
    v = (lat - dem.min_lat) / (dem.max_lat - dem.min_lat) if dem.max_lat != dem.min_lat else 0.5
    u = max(0.0, min(1.0, u))
    v = max(0.0, min(1.0, v))

    col_f = u * (cols - 1)
    row_f = v * (rows - 1)
    c0 = int(np.floor(col_f))
    r0 = int(np.floor(row_f))
    c1 = min(c0 + 1, cols - 1)
    r1 = min(r0 + 1, rows - 1)
    dc = col_f - c0
    dr = row_f - r0

    z00 = float(grid[r0][c0])
    z10 = float(grid[r0][c1])
    z01 = float(grid[r1][c0])
    z11 = float(grid[r1][c1])

    z0 = z00 * (1 - dc) + z10 * dc
    z1 = z01 * (1 - dc) + z11 * dc
    return round(z0 * (1 - dr) + z1 * dr, 2)


def _save_dem(db: Session, payload: TerrainDEMCreate) -> TerrainDEM:
    flat = [float(v) for row in payload.elevation_grid for v in row]
    dem = TerrainDEM(
        name=payload.name,
        rows=len(payload.elevation_grid),
        cols=len(payload.elevation_grid[0]),
        min_lat=payload.min_lat,
        max_lat=payload.max_lat,
        min_lon=payload.min_lon,
        max_lon=payload.max_lon,
        min_elevation=round(min(flat), 2),
        max_elevation=round(max(flat), 2),
        elevation_grid=[[round(float(v), 2) for v in row] for row in payload.elevation_grid],
    )
    db.add(dem)
    db.commit()
    db.refresh(dem)
    return dem


@router.get("/dems", response_model=list[TerrainDEMSummaryOut])
def list_dems(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[TerrainDEM]:
    return db.query(TerrainDEM).order_by(TerrainDEM.created_at.desc()).all()


@router.post("/dem", response_model=TerrainDEMSummaryOut, status_code=status.HTTP_201_CREATED)
def create_dem(
    payload: TerrainDEMCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> TerrainDEM:
    """RF-02.1 y RF-02.2: Registrar y procesar un Modelo Digital de Elevación (DEM) en JSON."""
    return _save_dem(db, payload)


@router.post("/dem/import", response_model=TerrainDEMSummaryOut, status_code=status.HTTP_201_CREATED)
async def import_dem_file(
    file: UploadFile = File(...),
    name: str = Query(default="DEM Importado"),
    grid_size: int = Query(default=25, ge=5, le=120, description="Resolución si el CSV contiene puntos dispersos"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> TerrainDEM:
    """
    RF-02.1, RF-02.2, RF-02.3: Importa un archivo DEM en formato:
    - `.json`: objeto con min_lat, max_lat, min_lon, max_lon y elevation_grid.
    - `.csv`: puntos topográficos (latitude, longitude, elevation_msnm) interpolados a malla regular 3D.
    - `.asc`: Esri ASCII Grid estándar (ncols, nrows, xllcorner, yllcorner, cellsize, NODATA_value).
    """
    filename = (file.filename or "").lower()
    raw_bytes = await file.read()
    text = raw_bytes.decode("utf-8-sig")

    if filename.endswith(".json"):
        try:
            doc = json.loads(text)
            doc.setdefault("name", name)
            payload = TerrainDEMCreate.model_validate(doc)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"DEM JSON inválido: {exc}") from exc
        return _save_dem(db, payload)

    if filename.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        lats: list[float] = []
        lons: list[float] = []
        elevs: list[float] = []
        for row in reader:
            norm = {k.strip().lower(): v.strip() for k, v in row.items() if k and isinstance(v, str)}
            lat = float(norm.get("latitude") or norm.get("latitud") or norm.get("lat") or "")
            lon = float(norm.get("longitude") or norm.get("longitud") or norm.get("lon") or "")
            elev = float(norm.get("elevation_msnm") or norm.get("elevacion") or norm.get("elevation") or norm.get("z") or "")
            lats.append(lat)
            lons.append(lon)
            elevs.append(elev)

        if len(lats) < 4:
            raise HTTPException(status_code=400, detail="Se requieren al menos 4 puntos topográficos en el CSV.")

        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)
        if min_lat == max_lat or min_lon == max_lon:
            raise HTTPException(status_code=400, detail="Los puntos deben cubrir un área 2D (lat y lon variables).")

        lin_lon = np.linspace(min_lon, max_lon, grid_size)
        lin_lat = np.linspace(min_lat, max_lat, grid_size)
        grid_lon, grid_lat = np.meshgrid(lin_lon, lin_lat)
        points = np.column_stack((lons, lats))
        values = np.array(elevs, dtype=float)

        interp = griddata(points, values, (grid_lon, grid_lat), method="linear")
        nearest = griddata(points, values, (grid_lon, grid_lat), method="nearest")
        final_grid = np.where(np.isnan(interp), nearest, interp)

        payload = TerrainDEMCreate(
            name=name,
            min_lat=min_lat,
            max_lat=max_lat,
            min_lon=min_lon,
            max_lon=max_lon,
            elevation_grid=final_grid.tolist(),
        )
        return _save_dem(db, payload)

    if filename.endswith(".asc"):
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        header: dict[str, float] = {}
        data_start = 0
        for idx, ln in enumerate(lines):
            parts = ln.split()
            if len(parts) == 2 and parts[0].lower() in (
                "ncols",
                "nrows",
                "xllcorner",
                "yllcorner",
                "xllcenter",
                "yllcenter",
                "cellsize",
                "nodata_value",
            ):
                header[parts[0].lower()] = float(parts[1])
                data_start = idx + 1
            else:
                break

        ncols = int(header.get("ncols", 0))
        nrows = int(header.get("nrows", 0))
        cellsize = header.get("cellsize", 0.001)
        min_lon = header.get("xllcorner", header.get("xllcenter", -93.19))
        min_lat = header.get("yllcorner", header.get("yllcenter", 16.70))
        nodata = header.get("nodata_value", -9999.0)

        if ncols < 2 or nrows < 2:
            raise HTTPException(status_code=400, detail="Encabezado Esri ASCII Grid (.asc) incompleto.")

        vals: list[float] = []
        for ln in lines[data_start:]:
            vals.extend(float(tok) for tok in ln.split())
        if len(vals) < nrows * ncols:
            raise HTTPException(status_code=400, detail="Datos insuficientes en la grilla .asc.")

        arr = np.array(vals[: nrows * ncols], dtype=float).reshape((nrows, ncols))
        valid_vals = arr[arr != nodata]
        fill_val = float(np.mean(valid_vals)) if valid_vals.size > 0 else 0.0
        arr = np.where(arr == nodata, fill_val, arr)
        # En ASCII Grid la fila 0 es el norte; invertimos a sur->norte para consistencia con min_lat->max_lat
        arr_south_to_north = np.flipud(arr)

        payload = TerrainDEMCreate(
            name=name,
            min_lat=min_lat,
            max_lat=min_lat + nrows * cellsize,
            min_lon=min_lon,
            max_lon=min_lon + ncols * cellsize,
            elevation_grid=arr_south_to_north.tolist(),
        )
        return _save_dem(db, payload)

    raise HTTPException(status_code=400, detail="Formato DEM no soportado. Usa .json, .csv o .asc.")


@router.get("/dem")
def get_3d_terrain_model(
    dem_id: str | None = Query(default=None, description="ID del DEM; si se omite devuelve el más reciente"),
    pollutant: str = Query(default="PM2.5", description="Contaminante para mostrar en la superposición de estaciones"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    RF-02.3, RF-02.4, RF-02.5 y RF-02.6:
    Devuelve la malla 3D del terreno lista para Three.js junto con las estaciones de monitoreo
    proyectadas en coordenadas 3D sobre el modelo.
    """
    if dem_id:
        dem = db.query(TerrainDEM).filter(TerrainDEM.id == dem_id).first()
    else:
        dem = db.query(TerrainDEM).order_by(TerrainDEM.created_at.desc()).first()

    if not dem:
        raise HTTPException(status_code=404, detail="No hay modelos DEM cargados en el sistema.")

    width_units = 100.0
    depth_units = 100.0
    elev_span = max(dem.max_elevation - dem.min_elevation, 1.0)

    stations = db.query(Station).all()
    stations_overlay: list[dict[str, Any]] = []

    for st in stations:
        in_bounds = (dem.min_lat <= st.latitude <= dem.max_lat) and (dem.min_lon <= st.longitude <= dem.max_lon)
        u = (st.longitude - dem.min_lon) / (dem.max_lon - dem.min_lon)
        v = (st.latitude - dem.min_lat) / (dem.max_lat - dem.min_lat)
        x_3d = round((u - 0.5) * width_units, 3)
        z_3d = round((0.5 - v) * depth_units, 3)  # En Three.js -Z suele apuntar al Norte
        dem_elev = _bilinear_elevation(dem, st.latitude, st.longitude)
        norm_y = round(((st.elevation_msnm - dem.min_elevation) / elev_span) * 25.0, 3)

        latest_m = (
            db.query(Measurement)
            .filter(Measurement.station_id == st.id, Measurement.pollutant == pollutant.upper())
            .order_by(Measurement.measured_at.desc())
            .first()
        )

        stations_overlay.append(
            {
                "id": st.id,
                "code": st.code,
                "name": st.name,
                "is_active": st.is_active,
                "in_dem_bounds": in_bounds,
                "latitude": st.latitude,
                "longitude": st.longitude,
                "station_elevation_msnm": st.elevation_msnm,
                "terrain_elevation_msnm": dem_elev,
                "position_3d": {"x": x_3d, "y": norm_y, "z": z_3d},
                "latest_measurement": (
                    {
                        "pollutant": latest_m.pollutant,
                        "value": latest_m.value,
                        "unit": latest_m.unit,
                        "measured_at": latest_m.measured_at.isoformat(),
                    }
                    if latest_m
                    else None
                ),
            }
        )

    return {
        "dem": {
            "id": dem.id,
            "name": dem.name,
            "rows": dem.rows,
            "cols": dem.cols,
            "bounds": {
                "min_lat": dem.min_lat,
                "max_lat": dem.max_lat,
                "min_lon": dem.min_lon,
                "max_lon": dem.max_lon,
            },
            "min_elevation_msnm": dem.min_elevation,
            "max_elevation_msnm": dem.max_elevation,
            "elevation_grid": dem.elevation_grid,
            "scene_dimensions": {
                "width": width_units,
                "depth": depth_units,
                "recommended_height_scale": 25.0,
            },
        },
        "controls_capabilities": {
            "zoom": True,
            "rotate": True,
            "pan": True,
        },
        "stations_overlay": stations_overlay,
    }
