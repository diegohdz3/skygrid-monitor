# Backend — SkyGrid Monitor (FastAPI)

API REST geoespacial y ambiental construida con **Python + FastAPI + SQLAlchemy**.

## Cómo levantar el servidor en desarrollo

Desde la carpeta `backend/`:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

* **Documentación interactiva Swagger UI:** http://localhost:8000/docs
* **Health check:** http://localhost:8000/health

## Usuarios Semilla (Creados automáticamente al iniciar)

| Rol | Correo | Contraseña | Permisos principales |
| :--- | :--- | :--- | :--- |
| `admin` | `admin@skygrid.mx` | `Admin123!` | Gestión de usuarios, estaciones, zonas y configuración |
| `tecnico` | `tecnico@skygrid.mx` | `Tecnico123!` | Captura/importación geográfica, contaminantes y meteorología |
| `analista` | `analista@skygrid.mx` | `Analista123!` | Zonas de estudio, mapas de interpolación, análisis y reportes |
| `consulta` | `consulta@skygrid.mx` | `Consulta123!` | Solo lectura de mapas, estaciones, indicadores y reportes |

## Ejecutar pruebas automatizadas

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Módulos implementados

### Fase 1 (Día 1)
- **RF-10 (`app/routers/auth.py`):** Login JWT, logout, perfil `/auth/me`, CRUD de usuarios y control de acceso por los 4 roles.
- **RF-01 (`app/routers/geo.py`):** CRUD de coordenadas/elevaciones y polígonos GeoJSON, validación geográfica estricta e importador masivo `.csv`, `.xlsx` y `.geojson`.
- **RF-03 (`app/routers/stations.py`):** CRUD de estaciones de monitoreo, activación/desactivación e historial unificado por estación.

### Fase 2 (Día 2)
- **RF-04 (`app/routers/measurements.py`):** CRUD de concentraciones (`PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `O3`), validación numérica con rangos configurables (`/measurements/configs`) e importador `.csv` y `.xlsx`.
- **RF-05 (`app/routers/weather.py`):** Registro e importación `.csv`/`.xlsx` de temperatura (`°C`), velocidad (`m/s`, `km/h`) y dirección del viento (grados `0-360` o puntos cardinales), más correlación de Pearson con contaminantes (`/weather/correlation`).
- **RF-02 (`app/routers/terrain.py`):** Modelos Digitales de Elevación (DEM) en `.json`, `.csv` (interpolado a grilla) y `.asc` (Esri ASCII Grid), generando malla 3D con superposición de estaciones proyectadas (`/geo/terrain/dem`).

### Fase 3 (Completa RF-01 a RF-10)
- **RF-06 (`app/routers/maps.py`, `app/services/interpolation.py`):** Mapas de contaminación mediante interpolación espacial **IDW** y **Ordinary Kriging**, diferenciando explícitamente mediciones reales vs. estimaciones, superposición cromática sobre la malla 3D (`terrain_3d_overlay`) y exportación descargable en **PNG y PDF** (`/maps/export`).
- **RF-07 (`app/routers/analytics.py`):** Detección de zonas críticas según umbrales configurables, puntos de mapa de calor (`heatmap_points`), estadísticas (`mín`, `máx`, `promedio`) y ranking de estaciones con mayor contaminación (`/analytics/critical-zones`).
- **RF-08 (`app/routers/analytics.py`):** Consultas agregadas por `day`, `week`, `month`, `year` (`/analytics/temporal`) y comparación entre dos o más fechas (`/analytics/compare`).
- **RF-09 (`app/routers/reports.py`):** Reportes por contaminante (`/reports/by-pollutant`), por estación (`/reports/by-station/{ref}`) y de zonas críticas (`/reports/critical-zones`) exportables en **JSON, CSV y PDF**.
