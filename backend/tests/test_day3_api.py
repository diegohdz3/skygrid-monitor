import os
import pytest
from fastapi.testclient import TestClient

os.environ["DATABASE_URL"] = "sqlite:///./test_skygrid_phase3.db"

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("./test_skygrid_phase3.db"):
        os.remove("./test_skygrid_phase3.db")


def get_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_rf06_interpolation_idw_kriging_3d_and_exports(client: TestClient):
    analista_h = get_headers(client, "analista@skygrid.mx", "Analista123!")

    # Interpolación IDW para PM2.5 + superposición 3D (RF-06.1, RF-06.7, RF-06.8)
    idw_resp = client.get(
        "/api/v1/maps/interpolation?pollutant=PM2.5&method=idw&grid_size=15&include_3d_overlay=true",
        headers=analista_h,
    )
    assert idw_resp.status_code == 200
    idw_data = idw_resp.json()
    assert len(idw_data["real_measurements"]) >= 4
    assert all(m["is_estimated"] is False for m in idw_data["real_measurements"])
    assert idw_data["interpolated_surface"]["is_estimated"] is True
    assert idw_data["interpolated_surface"]["rows"] == 15
    assert idw_data["terrain_3d_overlay"] is not None
    assert idw_data["terrain_3d_overlay"]["rows"] == 20

    # Interpolación Ordinary Kriging para gas NO2 (RF-06.2, RF-06.7)
    krig_resp = client.get(
        "/api/v1/maps/interpolation?pollutant=NO2&method=kriging&grid_size=12",
        headers=analista_h,
    )
    assert krig_resp.status_code == 200
    krig_data = krig_resp.json()
    assert krig_data["interpolated_surface"]["kriging_variance_grid"] is not None
    assert len(krig_data["heatmap_points"]) == 144

    # Exportar mapa como imagen PNG y documento PDF (RF-06.9)
    png_resp = client.get("/api/v1/maps/export?pollutant=PM2.5&method=idw&format=png", headers=analista_h)
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"
    assert png_resp.content.startswith(b"\x89PNG")

    pdf_resp = client.get("/api/v1/maps/export?pollutant=PM2.5&method=kriging&format=pdf", headers=analista_h)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")


def test_rf07_and_rf08_critical_zones_and_temporal_comparison(client: TestClient):
    consulta_h = get_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Zonas de mayor concentración y ranking de estaciones (RF-07.1 - RF-07.6)
    cz_resp = client.get("/api/v1/analytics/critical-zones?pollutant=PM2.5", headers=consulta_h)
    assert cz_resp.status_code == 200
    cz = cz_resp.json()
    assert len(cz["top_polluted_stations"]) == 4
    # EST-PON-03 tiene el perfil industrial más alto en semilla
    assert cz["top_polluted_stations"][0]["station_code"] == "EST-PON-03"
    assert cz["global_statistics"]["max_concentration"] >= cz["global_statistics"]["avg_concentration"]

    # Consultas temporales por día, semana, mes y año (RF-08.1)
    for gran in ("day", "week", "month", "year"):
        t_resp = client.get(
            f"/api/v1/analytics/temporal?pollutant=PM10&granularity={gran}",
            headers=consulta_h,
        )
        assert t_resp.status_code == 200
        assert len(t_resp.json()["series"]) >= 1

    # Comparación entre dos o más fechas (RF-08.2)
    cmp_auto = client.get("/api/v1/analytics/compare?pollutant=PM2.5", headers=consulta_h)
    assert cmp_auto.status_code == 200
    cmp_body = cmp_auto.json()
    assert len(cmp_body["compared_dates"]) >= 2
    assert len(cmp_body["station_comparisons"]) == 4
    assert cmp_body["overall_change_first_to_last"]["delta_avg"] is not None


def test_rf09_reports_json_csv_and_pdf(client: TestClient):
    consulta_h = get_headers(client, "consulta@skygrid.mx", "Consulta123!")

    # Reporte por contaminante en JSON, CSV y PDF (RF-09.1)
    r_json = client.get("/api/v1/reports/by-pollutant?pollutant=PM2.5&format=json", headers=consulta_h)
    assert r_json.status_code == 200
    assert len(r_json.json()["stations_summary"]) == 4

    r_csv = client.get("/api/v1/reports/by-pollutant?pollutant=PM2.5&format=csv", headers=consulta_h)
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]

    r_pdf = client.get("/api/v1/reports/by-pollutant?pollutant=PM2.5&format=pdf", headers=consulta_h)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF")

    # Reporte por estación en JSON y PDF (RF-09.2)
    st_json = client.get("/api/v1/reports/by-station/EST-CEN-01?format=json", headers=consulta_h)
    assert st_json.status_code == 200
    assert len(st_json.json()["pollutants_summary"]) == 6
    assert st_json.json()["weather_summary"] is not None

    st_pdf = client.get("/api/v1/reports/by-station/EST-CEN-01?format=pdf", headers=consulta_h)
    assert st_pdf.status_code == 200
    assert st_pdf.content.startswith(b"%PDF")

    # Reporte de zonas críticas por contaminante (RF-07.7)
    cz_pdf = client.get("/api/v1/reports/critical-zones?pollutant=PM2.5&format=pdf", headers=consulta_h)
    assert cz_pdf.status_code == 200
    assert cz_pdf.content.startswith(b"%PDF")
