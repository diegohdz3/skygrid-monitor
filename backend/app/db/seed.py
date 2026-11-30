import math
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import (
    GeoFeature,
    Measurement,
    PollutantConfig,
    Station,
    TerrainDEM,
    User,
    WeatherObservation,
)


def seed_initial_data(db: Session) -> None:
    """Puebla usuarios por rol, umbrales configurables y estaciones demo si la BD está vacía."""
    if db.query(User).count() == 0:
        demo_users = [
            User(
                name="Administrador General",
                email="admin@skygrid.mx",
                hashed_password=hash_password("Admin123!"),
                role="admin",
            ),
            User(
                name="Técnico Ambiental",
                email="tecnico@skygrid.mx",
                hashed_password=hash_password("Tecnico123!"),
                role="tecnico",
            ),
            User(
                name="Analista Ambiental",
                email="analista@skygrid.mx",
                hashed_password=hash_password("Analista123!"),
                role="analista",
            ),
            User(
                name="Usuario de Consulta",
                email="consulta@skygrid.mx",
                hashed_password=hash_password("Consulta123!"),
                role="consulta",
            ),
        ]
        db.add_all(demo_users)

    if db.query(PollutantConfig).count() == 0:
        configs = [
            PollutantConfig(
                pollutant="PM2.5",
                default_unit="ug/m3",
                min_valid=0.0,
                max_valid=1000.0,
                moderate_threshold=12.1,
                unhealthy_threshold=35.5,
                critical_threshold=55.5,
            ),
            PollutantConfig(
                pollutant="PM10",
                default_unit="ug/m3",
                min_valid=0.0,
                max_valid=2000.0,
                moderate_threshold=55.0,
                unhealthy_threshold=155.0,
                critical_threshold=255.0,
            ),
            PollutantConfig(
                pollutant="NO2",
                default_unit="ug/m3",
                min_valid=0.0,
                max_valid=2000.0,
                moderate_threshold=53.0,
                unhealthy_threshold=100.0,
                critical_threshold=360.0,
            ),
            PollutantConfig(
                pollutant="SO2",
                default_unit="ug/m3",
                min_valid=0.0,
                max_valid=2000.0,
                moderate_threshold=35.0,
                unhealthy_threshold=75.0,
                critical_threshold=185.0,
            ),
            PollutantConfig(
                pollutant="CO",
                default_unit="ppm",
                min_valid=0.0,
                max_valid=200.0,
                moderate_threshold=4.5,
                unhealthy_threshold=9.5,
                critical_threshold=15.5,
            ),
            PollutantConfig(
                pollutant="O3",
                default_unit="ug/m3",
                min_valid=0.0,
                max_valid=1000.0,
                moderate_threshold=100.0,
                unhealthy_threshold=160.0,
                critical_threshold=240.0,
            ),
        ]
        db.add_all(configs)

    if db.query(Station).count() == 0:
        stations = [
            Station(
                code="EST-CEN-01",
                name="Estación Centro Metropolitano",
                description="Monitoreo urbano de tráfico intenso",
                location_name="Zona Centro",
                latitude=16.7516,
                longitude=-93.1161,
                elevation_msnm=522.0,
                is_active=True,
            ),
            Station(
                code="EST-NOR-02",
                name="Estación Cañón Norte",
                description="Referencia de ladera norte a mayor altitud",
                location_name="Mirador Norte",
                latitude=16.7850,
                longitude=-93.1050,
                elevation_msnm=890.0,
                is_active=True,
            ),
            Station(
                code="EST-PON-03",
                name="Estación Zona Industrial Poniente",
                description="Monitoreo industrial y corredor poniente",
                location_name="Parque Industrial",
                latitude=16.7580,
                longitude=-93.1720,
                elevation_msnm=565.0,
                is_active=True,
            ),
            Station(
                code="EST-SUR-04",
                name="Estación Reserva Sur",
                description="Estación perimetral sur",
                location_name="Meseta Sur",
                latitude=16.7180,
                longitude=-93.1200,
                elevation_msnm=780.0,
                is_active=True,
            ),
        ]
        db.add_all(stations)
        db.flush()

        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        base_profiles = [
            {"PM2.5": 44.0, "PM10": 92.0, "NO2": 68.0, "SO2": 28.0, "CO": 3.8, "O3": 112.0, "temp": 28.5, "wind": 2.6},
            {"PM2.5": 16.5, "PM10": 38.0, "NO2": 24.0, "SO2": 11.0, "CO": 1.2, "O3": 88.0, "temp": 22.0, "wind": 5.4},
            {"PM2.5": 64.2, "PM10": 168.0, "NO2": 115.0, "SO2": 82.0, "CO": 6.4, "O3": 145.0, "temp": 30.2, "wind": 1.8},
            {"PM2.5": 23.8, "PM10": 54.0, "NO2": 35.0, "SO2": 16.0, "CO": 1.9, "O3": 96.0, "temp": 25.0, "wind": 4.1},
        ]
        # Generar historial de 5 días para análisis temporal y comparación por fechas (RF-08)
        for day_offset in range(4, -1, -1):
            ts = now - timedelta(days=day_offset, hours=1)
            day_factor = 1.0 + (0.08 * (2 - day_offset))
            for st, prof in zip(stations, base_profiles):
                for pol in ("PM2.5", "PM10", "NO2", "SO2", "CO", "O3"):
                    unit = "ppm" if pol == "CO" else "ug/m3"
                    db.add(
                        Measurement(
                            station_id=st.id,
                            pollutant=pol,
                            value=round(prof[pol] * day_factor, 2),
                            unit=unit,
                            measured_at=ts,
                        )
                    )
                db.add(
                    WeatherObservation(
                        station_id=st.id,
                        temperature_c=round(prof["temp"] + (0.4 * (2 - day_offset)), 1),
                        wind_speed=round(prof["wind"], 2),
                        wind_speed_unit="m/s",
                        wind_direction_deg=45.0,
                        wind_direction_cardinal="NE",
                        observed_at=ts,
                    )
                )

    if db.query(GeoFeature).count() == 0:
        study_polygon = GeoFeature(
            name="Cuenca Atmosférica Principal",
            description="Polígono base de la región de estudio",
            feature_type="Polygon",
            coordinates_json=[
                [
                    [-93.1900, 16.7050],
                    [-93.0800, 16.7050],
                    [-93.0800, 16.8000],
                    [-93.1900, 16.8000],
                    [-93.1900, 16.7050],
                ]
            ],
        )
        db.add(study_polygon)

    if db.query(TerrainDEM).count() == 0:
        rows, cols = 20, 20
        min_lat, max_lat = 16.7000, 16.8000
        min_lon, max_lon = -93.1900, -93.0400
        grid: list[list[float]] = []
        for r in range(rows):
            ny = (r / (rows - 1)) * 2.0 - 1.0  # -1 (sur) a +1 (norte)
            row_vals: list[float] = []
            for c in range(cols):
                nx = (c / (cols - 1)) * 2.0 - 1.0  # -1 (poniente) a +1 (oriente)
                # Valle central (~515 m) rodeado de meseta sur y cañón norte (~950 m)
                valley = 515.0 + 380.0 * (ny**2) + 85.0 * (nx**2) + 45.0 * math.sin(nx * 2.5) * math.cos(ny * 2.0)
                row_vals.append(round(valley, 1))
            grid.append(row_vals)

        flat = [v for row in grid for v in row]
        db.add(
            TerrainDEM(
                name="DEM Valle Central (Semilla 20x20)",
                rows=rows,
                cols=cols,
                min_lat=min_lat,
                max_lat=max_lat,
                min_lon=min_lon,
                max_lon=max_lon,
                min_elevation=min(flat),
                max_elevation=max(flat),
                elevation_grid=grid,
            )
        )

    db.commit()
