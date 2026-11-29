import csv
import io
import json
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_roles
from app.db.models import GeoFeature, User
from app.db.session import get_db
from app.schemas.geo import GeoZoneCreate, GeoZoneOut, GeoZoneUpdate, validate_lat_lon

router = APIRouter(prefix="/geo", tags=["RF-01: Gestión Geográfica"])


def _close_polygon_ring(coords: list[list[float]]) -> list[list[list[float]]]:
    ring = [[float(pair[0]), float(pair[1])] for pair in coords]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return [ring]


@router.get("/zones")
def list_geo_zones(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Devuelve zonas y puntos tanto en lista como en FeatureCollection GeoJSON (RF-01.4)."""
    items = db.query(GeoFeature).order_by(GeoFeature.created_at.desc()).all()
    geojson_features = [
        {
            "type": "Feature",
            "id": item.id,
            "properties": {
                "name": item.name,
                "description": item.description,
                "elevation_msnm": item.elevation_msnm,
                "created_at": item.created_at.isoformat(),
            },
            "geometry": {
                "type": item.feature_type,
                "coordinates": item.coordinates_json,
            },
        }
        for item in items
    ]
    return {
        "items": [GeoZoneOut.model_validate(i).model_dump() for i in items],
        "geojson": {
            "type": "FeatureCollection",
            "features": geojson_features,
        },
    }


@router.post("/zones", response_model=GeoZoneOut, status_code=status.HTTP_201_CREATED)
def create_geo_zone(
    payload: GeoZoneCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> GeoFeature:
    if payload.feature_type == "Point":
        coords: list | dict = [payload.longitude, payload.latitude]
    else:
        assert payload.polygon_coordinates is not None
        coords = _close_polygon_ring(payload.polygon_coordinates)

    feature = GeoFeature(
        name=payload.name,
        description=payload.description,
        feature_type=payload.feature_type,
        latitude=payload.latitude,
        longitude=payload.longitude,
        elevation_msnm=payload.elevation_msnm,
        coordinates_json=coords,
    )
    db.add(feature)
    db.commit()
    db.refresh(feature)
    return feature


@router.put("/zones/{zone_id}", response_model=GeoZoneOut)
def update_geo_zone(
    zone_id: str,
    payload: GeoZoneUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> GeoFeature:
    feature = db.query(GeoFeature).filter(GeoFeature.id == zone_id).first()
    if not feature:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Elemento geográfico no encontrado.")

    if payload.name is not None:
        feature.name = payload.name
    if payload.description is not None:
        feature.description = payload.description
    if payload.elevation_msnm is not None:
        feature.elevation_msnm = payload.elevation_msnm

    if feature.feature_type == "Point" and (payload.latitude is not None or payload.longitude is not None):
        new_lat = payload.latitude if payload.latitude is not None else feature.latitude
        new_lon = payload.longitude if payload.longitude is not None else feature.longitude
        if new_lat is None or new_lon is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coordenadas incompletas.")
        try:
            validate_lat_lon(new_lat, new_lon)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        feature.latitude = new_lat
        feature.longitude = new_lon
        feature.coordinates_json = [new_lon, new_lat]

    if feature.feature_type == "Polygon" and payload.polygon_coordinates is not None:
        if len(payload.polygon_coordinates) < 3:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Un polígono requiere al menos 3 vértices.",
            )
        for pair in payload.polygon_coordinates:
            try:
                validate_lat_lon(float(pair[1]), float(pair[0]))
            except (ValueError, IndexError) as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        feature.coordinates_json = _close_polygon_ring(payload.polygon_coordinates)

    db.commit()
    db.refresh(feature)
    return feature


@router.delete("/zones/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_geo_zone(
    zone_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> None:
    feature = db.query(GeoFeature).filter(GeoFeature.id == zone_id).first()
    if not feature:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Elemento geográfico no encontrado.")
    db.delete(feature)
    db.commit()


@router.post("/zones/import")
async def import_geo_zones(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "tecnico", "analista")),
) -> dict[str, Any]:
    """RF-01.3 y RF-01.6: Importar coordenadas y zonas desde CSV, Excel (.xlsx) o GeoJSON."""
    filename = (file.filename or "").lower()
    raw_bytes = await file.read()
    imported = 0
    errors: list[dict[str, Any]] = []

    if filename.endswith((".geojson", ".json")):
        try:
            doc = json.loads(raw_bytes.decode("utf-8-sig"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Archivo GeoJSON inválido: {exc}") from exc

        features = doc.get("features", [doc] if doc.get("type") == "Feature" else [])
        for idx, feat in enumerate(features, start=1):
            try:
                geom = feat.get("geometry") or {}
                props = feat.get("properties") or {}
                gtype = geom.get("type")
                coords = geom.get("coordinates")
                name = str(props.get("name") or f"GeoJSON-{idx}")
                elev = props.get("elevation_msnm")
                elev_val = float(elev) if elev is not None else None

                if gtype == "Point":
                    lon, lat = float(coords[0]), float(coords[1])
                    validate_lat_lon(lat, lon)
                    db.add(
                        GeoFeature(
                            name=name,
                            description=props.get("description"),
                            feature_type="Point",
                            latitude=lat,
                            longitude=lon,
                            elevation_msnm=elev_val,
                            coordinates_json=[lon, lat],
                        )
                    )
                    imported += 1
                elif gtype == "Polygon":
                    ring = coords[0]
                    for pair in ring:
                        validate_lat_lon(float(pair[1]), float(pair[0]))
                    db.add(
                        GeoFeature(
                            name=name,
                            description=props.get("description"),
                            feature_type="Polygon",
                            elevation_msnm=elev_val,
                            coordinates_json=_close_polygon_ring(ring),
                        )
                    )
                    imported += 1
                else:
                    errors.append({"row": idx, "error": f"Geometría no soportada: {gtype}"})
            except Exception as exc:
                errors.append({"row": idx, "error": str(exc)})

    elif filename.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        for idx, row in enumerate(reader, start=2):
            try:
                norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
                name = norm.get("name") or norm.get("nombre") or f"Punto-{idx}"
                lat = float(norm.get("latitude") or norm.get("latitud") or norm.get("lat") or "")
                lon = float(norm.get("longitude") or norm.get("longitud") or norm.get("lon") or norm.get("lng") or "")
                validate_lat_lon(lat, lon)
                elev_raw = norm.get("elevation_msnm") or norm.get("elevacion") or norm.get("msnm")
                elev_val = float(elev_raw) if elev_raw not in (None, "") else None

                db.add(
                    GeoFeature(
                        name=name,
                        description=norm.get("description") or norm.get("descripcion"),
                        feature_type="Point",
                        latitude=lat,
                        longitude=lon,
                        elevation_msnm=elev_val,
                        coordinates_json=[lon, lat],
                    )
                )
                imported += 1
            except Exception as exc:
                errors.append({"row": idx, "error": str(exc)})

    elif filename.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers_raw = next(rows_iter, None)
        if not headers_raw:
            raise HTTPException(status_code=400, detail="El archivo Excel está vacío.")
        headers = [str(h).strip().lower() if h is not None else "" for h in headers_raw]
        for idx, values in enumerate(rows_iter, start=2):
            try:
                norm = dict(zip(headers, values))
                name = str(norm.get("name") or norm.get("nombre") or f"Punto-{idx}")
                lat = float(norm.get("latitude") or norm.get("latitud") or norm.get("lat"))
                lon = float(norm.get("longitude") or norm.get("longitud") or norm.get("lon"))
                validate_lat_lon(lat, lon)
                elev_raw = norm.get("elevation_msnm") or norm.get("elevacion") or norm.get("msnm")
                elev_val = float(elev_raw) if elev_raw is not None and str(elev_raw).strip() != "" else None

                db.add(
                    GeoFeature(
                        name=name,
                        description=str(norm.get("description") or "") or None,
                        feature_type="Point",
                        latitude=lat,
                        longitude=lon,
                        elevation_msnm=elev_val,
                        coordinates_json=[lon, lat],
                    )
                )
                imported += 1
            except Exception as exc:
                errors.append({"row": idx, "error": str(exc)})
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Formato no soportado. Usa .csv, .xlsx o .geojson.",
        )

    db.commit()
    return {"imported_count": imported, "error_count": len(errors), "errors": errors}
