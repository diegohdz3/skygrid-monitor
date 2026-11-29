# Backend — SkyGrid Monitor

Módulo de API REST, autenticación por roles, ingesta de mediciones/clima, procesamiento de elevación (DEM) e interpolación espacial (IDW y Kriging).

## Responsabilidades (RF)
- **RF-10:** Autenticación JWT y control de acceso por roles (`admin`, `tecnico`, `analista`, `consulta`).
- **RF-01 y RF-03:** Gestión de zonas geográficas (coordenadas, elevación, polígonos) y estaciones de monitoreo.
- **RF-04 y RF-05:** Registro e importación CSV/Excel de contaminantes (`PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `O3`) y variables meteorológicas.
- **RF-02 y RF-06:** Procesamiento de modelos digitales de elevación (DEM) e interpolación espacial (IDW / Kriging).
- **RF-07, RF-08, RF-09:** Detección de zonas críticas, comparación temporal y datos para reportes.
