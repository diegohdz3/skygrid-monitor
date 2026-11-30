import io
import json
import os
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

os.environ["DATABASE_URL"] = "sqlite:///./test_skygrid_phase2.db"

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("./test_skygrid_phase2.db"):
        os.remove("./test_skygrid_phase2.db")


def get_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_rf04_measurements_crud_ranges_and_imports(client: TestClient):
    admin_h = get_headers(client, "admin@skygrid.mx", "Admin123!")
    tecnico_h = get_headers(client, "tecnico@skygrid.mx", "Tecnico123!")
    consulta_h = get_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Consultar rangos configurables (RF-04.10)
    cfg_resp = client.get("/api/v1/measurements/configs", headers=tecnico_h)
    assert cfg_resp.status_code == 200
    assert len(cfg_resp.json()) == 6

    # Crear medición manual con alias NO₂ y unidad µg/m³ (RF-04.3 - RF-04.7)
    create_resp = client.post(
        "/api/v1/measurements",
        headers=tecnico_h,
        json={
            "station_code": "EST-CEN-01",
            "pollutant": "NO₂",
            "value": 78.4,
            "unit": "µg/m³",
            "measured_at": "2026-11-30T14:00:00Z",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    m_id = create_resp.json()["id"]
    assert create_resp.json()["pollutant"] == "NO2"
    assert create_resp.json()["unit"] == "ug/m3"

    # Rechazar valor fuera de rango configurable (RF-04.10)
    out_of_range = client.post(
        "/api/v1/measurements",
        headers=tecnico_h,
        json={
            "station_code": "EST-CEN-01",
            "pollutant": "PM2.5",
            "value": 5000.0,
            "unit": "ug/m3",
            "measured_at": "2026-11-30T14:00:00Z",
        },
    )
    assert out_of_range.status_code == 422

    # Usuario consulta no puede registrar mediciones
    assert (
        client.post(
            "/api/v1/measurements",
            headers=consulta_h,
            json={
                "station_code": "EST-CEN-01",
                "pollutant": "CO",
                "value": 2.1,
                "unit": "ppm",
                "measured_at": "2026-11-30T14:00:00Z",
            },
        ).status_code
        == 403
    )

    # Editar medición existente (RF-04.9)
    upd_resp = client.put(
        f"/api/v1/measurements/{m_id}",
        headers=tecnico_h,
        json={"value": 81.0},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["value"] == 81.0

    # Admin actualiza rango máximo de CO (RF-04.10)
    cfg_upd = client.put(
        "/api/v1/measurements/configs/CO",
        headers=admin_h,
        json={"max_valid": 250.0},
    )
    assert cfg_upd.status_code == 200
    assert cfg_upd.json()["max_valid"] == 250.0

    # Importar CSV con registros válidos e inválidos (RF-04.8)
    csv_data = (
        "station_code,pollutant,value,unit,measured_at\n"
        "EST-CEN-01,PM10,95.2,ug/m3,2026-11-30T15:00:00Z\n"
        "EST-NOR-02,O3,112.0,ug/m3,2026-11-30T15:00:00Z\n"
        "EST-CEN-01,PM2.5,-15.0,ug/m3,2026-11-30T15:00:00Z\n"
    )
    imp_csv = client.post(
        "/api/v1/measurements/import",
        headers=tecnico_h,
        files={"file": ("mediciones.csv", io.BytesIO(csv_data.encode("utf-8")), "text/csv")},
    )
    assert imp_csv.status_code == 200
    assert imp_csv.json()["imported_count"] == 2
    assert imp_csv.json()["error_count"] == 1

    # Importar Excel .xlsx (RF-04.8)
    wb = Workbook()
    ws = wb.active
    ws.append(["station_code", "pollutant", "value", "unit", "measured_at"])
    ws.append(["EST-PON-03", "SO2", 44.5, "ug/m3", "2026-11-30T16:00:00Z"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    imp_xlsx = client.post(
        "/api/v1/measurements/import",
        headers=tecnico_h,
        files={
            "file": (
                "mediciones.xlsx",
                buf,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert imp_xlsx.status_code == 200
    assert imp_xlsx.json()["imported_count"] == 1


def test_rf05_weather_and_correlation(client: TestClient):
    tecnico_h = get_headers(client, "tecnico@skygrid.mx", "Tecnico123!")
    analista_h = get_headers(client, "analista@skygrid.mx", "Analista123!")

    # Registrar clima indicando punto cardinal en español 'SO' -> 'SW' / 225° (RF-05.1 - RF-05.5)
    w_resp = client.post(
        "/api/v1/weather",
        headers=tecnico_h,
        json={
            "station_code": "EST-CEN-01",
            "temperature_c": 29.4,
            "wind_speed": 18.0,
            "wind_speed_unit": "km/h",
            "wind_direction_cardinal": "SO",
            "observed_at": "2026-11-30T15:00:00Z",
        },
    )
    assert w_resp.status_code == 201, w_resp.text
    assert w_resp.json()["wind_direction_cardinal"] == "SW"
    assert w_resp.json()["wind_direction_deg"] == 225.0

    # Importar CSV meteorológico
    w_csv = (
        "station_code,temperature_c,wind_speed,wind_speed_unit,wind_direction_deg,observed_at\n"
        "EST-NOR-02,22.1,5.2,m/s,90,2026-11-30T15:00:00Z\n"
    )
    w_imp = client.post(
        "/api/v1/weather/import",
        headers=tecnico_h,
        files={"file": ("clima.csv", io.BytesIO(w_csv.encode("utf-8")), "text/csv")},
    )
    assert w_imp.status_code == 200
    assert w_imp.json()["imported_count"] == 1

    # Consultar correlación clima vs PM2.5 (RF-05.7)
    corr_resp = client.get("/api/v1/weather/correlation?pollutant=PM2.5", headers=analista_h)
    assert corr_resp.status_code == 200
    assert corr_resp.json()["paired_count"] >= 4
    assert "pearson_temperature_vs_concentration" in corr_resp.json()["correlations"]


def test_rf02_terrain_dem_3d_and_imports(client: TestClient):
    tecnico_h = get_headers(client, "tecnico@skygrid.mx", "Tecnico123!")
    consulta_h = get_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Consultar modelo 3D semilla con superposición de estaciones (RF-02.4, RF-02.6)
    dem_3d = client.get("/api/v1/geo/terrain/dem?pollutant=PM2.5", headers=consulta_h)
    assert dem_3d.status_code == 200
    body = dem_3d.json()
    assert body["dem"]["rows"] == 20
    assert body["dem"]["cols"] == 20
    assert len(body["stations_overlay"]) >= 4
    assert "position_3d" in body["stations_overlay"][0]

    # Importar DEM desde archivo JSON (RF-02.1)
    sample_dem = {
        "name": "DEM Prueba QA 3x3",
        "min_lat": 16.70,
        "max_lat": 16.80,
        "min_lon": -93.19,
        "max_lon": -93.05,
        "elevation_grid": [
            [520.0, 540.0, 580.0],
            [530.0, 515.0, 560.0],
            [750.0, 810.0, 860.0],
        ],
    }
    imp_json = client.post(
        "/api/v1/geo/terrain/dem/import?name=DEM_JSON",
        headers=tecnico_h,
        files={"file": ("terreno_dem_sample.json", io.BytesIO(json.dumps(sample_dem).encode("utf-8")), "application/json")},
    )
    assert imp_json.status_code == 201
    assert imp_json.json()["min_elevation"] == 515.0

    # Importar DEM desde CSV disperso interpolado a malla regular (RF-02.2, RF-02.3)
    topo_csv = (
        "latitude,longitude,elevation_msnm\n"
        "16.70,-93.19,600\n"
        "16.70,-93.05,620\n"
        "16.80,-93.19,880\n"
        "16.80,-93.05,910\n"
        "16.75,-93.12,520\n"
    )
    imp_csv = client.post(
        "/api/v1/geo/terrain/dem/import?name=DEM_CSV&grid_size=10",
        headers=tecnico_h,
        files={"file": ("topografia.csv", io.BytesIO(topo_csv.encode("utf-8")), "text/csv")},
    )
    assert imp_csv.status_code == 201
    assert imp_csv.json()["rows"] == 10
    assert imp_csv.json()["cols"] == 10

    # Importar DEM formato Esri ASCII Grid .asc
    asc_text = (
        "ncols 3\n"
        "nrows 3\n"
        "xllcorner -93.19\n"
        "yllcorner 16.70\n"
        "cellsize 0.05\n"
        "NODATA_value -9999\n"
        "850 870 890\n"
        "530 -9999 560\n"
        "700 720 740\n"
    )
    imp_asc = client.post(
        "/api/v1/geo/terrain/dem/import?name=DEM_ASC",
        headers=tecnico_h,
        files={"file": ("terreno.asc", io.BytesIO(asc_text.encode("utf-8")), "text/plain")},
    )
    assert imp_asc.status_code == 201
    assert imp_asc.json()["rows"] == 3
