# SkyGrid Monitor

Plataforma web para analizar la concentración de contaminantes atmosféricos en diferentes zonas de una región, con modelado tridimensional del terreno, interpolación espacial (IDW y Kriging) y análisis comparativo temporal.

## Estructura del Repositorio (Monorepo)

```text
skygrid-monitor/
├── backend/        # API REST, autenticación/roles, ingesta CSV/Excel, DEM e interpolación (IDW/Kriging)
├── frontend/       # Interfaz web, mapas 2D interactivos, visor 3D del terreno y dashboards
├── qa/             # Pruebas API/E2E, mocks y datasets de prueba (CSV, GeoJSON, DEM)
└── docs/           # Contrato de API (OpenAPI) y documentación técnica compartida
```

## Roles del Sistema (RF-10)
1. **Administrador (`admin`):** Gestiona usuarios, estaciones y configuración general (umbrales y rangos).
2. **Técnico ambiental (`tecnico`):** Registra datos de monitoreo (contaminantes) y variables meteorológicas (manual o CSV/Excel).
3. **Analista ambiental (`analista`):** Consulta información, genera mapas de interpolación/calor y realiza análisis comparativos y reportes.
4. **Usuario de consulta (`consulta`):** Visualiza mapas, indicadores y reportes en modo lectura.

## Requerimientos Funcionales Cubiertos
- **RF-01:** Gestión de información geográfica (coordenadas, m.s.n.m., polígonos, importación CSV/Excel/GeoJSON).
- **RF-02:** Generación y visualización de modelos 3D del terreno (DEM) con estaciones superpuestas.
- **RF-03:** Gestión de estaciones de monitoreo (CRUD, estado activo/inactivo, historial, mapa).
- **RF-04:** Registro de concentraciones de contaminantes (`PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `O3`).
- **RF-05:** Registro de variables meteorológicas (temperatura °C, velocidad y dirección del viento).
- **RF-06:** Mapas de contaminación mediante interpolación espacial (**IDW** y **Kriging**), superposición 3D y exportación imagen/PDF.
- **RF-07:** Identificación de zonas de mayor concentración, umbrales configurables, mapas de calor y estadísticas.
- **RF-08:** Análisis y comparación temporal (día, semana, mes, año y comparación entre fechas).
- **RF-09:** Generación de reportes por contaminante y por estación.
- **RF-10:** Administración y seguridad (login/logout, usuarios y roles).

## Flujo de Trabajo en Git (Equipo de 3)
- `main`: Rama estable lista para entrega/demo.
- `dev`: Rama de integración diaria.
- Ramas de trabajo por integrante/módulo:
  - Backend: `feat/backend-<modulo>` (ej. `feat/backend-auth`, `feat/backend-interpolation`)
  - Frontend: `feat/frontend-<modulo>` (ej. `feat/frontend-map2d`, `feat/frontend-terrain3d`)
  - QA / Tester: `feat/qa-<modulo>` (ej. `feat/qa-datasets`, `feat/qa-e2e`)

> **Regla clave con IA:** Antes de cambiar la estructura de una petición o respuesta JSON, actualizar primero `docs/contrato-api.yaml` para mantener sincronizados Frontend, Backend y QA.
