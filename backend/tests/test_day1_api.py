import io
import json
import os
import pytest
from fastapi.testclient import TestClient

os.environ["DATABASE_URL"] = "sqlite:///./test_skygrid.db"

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("./test_skygrid.db"):
        os.remove("./test_skygrid.db")


def get_auth_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_login_roles(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200

    admin_headers = get_auth_headers(client, "admin@skygrid.mx", "Admin123!")
    consulta_headers = get_auth_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Admin puede listar usuarios (RF-10.2)
    users_resp = client.get("/api/v1/users", headers=admin_headers)
    assert users_resp.status_code == 200
    assert len(users_resp.json()) >= 4

    # Usuario de consulta NO puede listar ni crear usuarios (RF-10.3)
    forbidden_resp = client.get("/api/v1/users", headers=consulta_headers)
    assert forbidden_resp.status_code == 403


def test_geo_zones_crud_and_imports(client: TestClient):
    tecnico_headers = get_auth_headers(client, "tecnico@skygrid.mx", "Tecnico123!")
    consulta_headers = get_auth_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Registrar punto con elevación válida (RF-01.1, RF-01.2)
    pt_resp = client.post(
        "/api/v1/geo/zones",
        headers=tecnico_headers,
        json={
            "name": "Cerro Mactumatzá",
            "feature_type": "Point",
            "latitude": 16.7215,
            "longitude": -93.1365,
            "elevation_msnm": 1150.0,
        },
    )
    assert pt_resp.status_code == 201

    # Validar rechazo de coordenadas fuera de rango (RF-01.6)
    bad_resp = client.post(
        "/api/v1/geo/zones",
        headers=tecnico_headers,
        json={
            "name": "Punto Inválido",
            "feature_type": "Point",
            "latitude": 125.0,
            "longitude": -93.1,
        },
    )
    assert bad_resp.status_code == 422

    # Usuario de consulta no puede crear zonas pero sí visualizarlas (RF-01.4)
    assert client.post(
        "/api/v1/geo/zones",
        headers=consulta_headers,
        json={"name": "X", "feature_type": "Point", "latitude": 16.7, "longitude": -93.1},
    ).status_code == 403

    list_resp = client.get("/api/v1/geo/zones", headers=consulta_headers)
    assert list_resp.status_code == 200
    assert list_resp.json()["geojson"]["type"] == "FeatureCollection"

    # Importar CSV con una fila válida y una inválida (RF-01.3)
    csv_content = "name,latitude,longitude,elevation_msnm\nPunto CSV 1,16.75,-93.11,530\nFila Mala,999,-93.1,500\n"
    csv_resp = client.post(
        "/api/v1/geo/zones/import",
        headers=tecnico_headers,
        files={"file": ("puntos.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")},
    )
    assert csv_resp.status_code == 200
    assert csv_resp.json()["imported_count"] == 1
    assert csv_resp.json()["error_count"] == 1

    # Importar GeoJSON con polígono (RF-01.3, RF-01.5)
    geojson_doc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Polígono Industrial"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-93.18, 16.74], [-93.15, 16.74], [-93.15, 16.77], [-93.18, 16.74]]],
                },
            }
        ],
    }
    gj_resp = client.post(
        "/api/v1/geo/zones/import",
        headers=tecnico_headers,
        files={"file": ("zona.geojson", io.BytesIO(json.dumps(geojson_doc).encode("utf-8")), "application/geo+json")},
    )
    assert gj_resp.status_code == 200
    assert gj_resp.json()["imported_count"] == 1


def test_stations_crud_toggle_and_history(client: TestClient):
    admin_headers = get_auth_headers(client, "admin@skygrid.mx", "Admin123!")
    analista_headers = get_auth_headers(client, "analista@skygrid.mx", "Analista123!")

    # Listar estaciones semilla (RF-03.7)
    st_list = client.get("/api/v1/stations", headers=analista_headers)
    assert st_list.status_code == 200
    assert len(st_list.json()) >= 4

    # Crear nueva estación como admin (RF-03.1 - RF-03.4)
    create_resp = client.post(
        "/api/v1/stations",
        headers=admin_headers,
        json={
            "code": "est-ori-05",
            "name": "Estación Oriente",
            "description": "Salida oriente",
            "location_name": "Chiapa Corredor",
            "latitude": 16.7400,
            "longitude": -93.0500,
            "elevation_msnm": 430.0,
        },
    )
    assert create_resp.status_code == 201
    station_id = create_resp.json()["id"]
    assert create_resp.json()["code"] == "EST-ORI-05"

    # Desactivar estación (RF-03.6)
    patch_resp = client.patch(
        f"/api/v1/stations/{station_id}/status",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["is_active"] is False

    # Consultar historial de una estación semilla (RF-03.5)
    seed_station_id = st_list.json()[0]["id"]
    hist_resp = client.get(f"/api/v1/stations/{seed_station_id}/history", headers=analista_headers)
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()["measurements"]) >= 1
    assert len(hist_resp.json()["weather_observations"]) >= 1
