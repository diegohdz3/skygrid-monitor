# QA y Testing — SkyGrid Monitor

Suite de pruebas automatizadas (API + E2E), mocks y datasets de prueba para validación continua de los requerimientos funcionales RF-01 a RF-10.

## Estructura sugerida
- `datasets/`: Archivos CSV, Excel, GeoJSON y DEM de prueba (válidos e inválidos).
- `mocks/`: Respuestas JSON de ejemplo basadas en `docs/contrato-api.yaml` para desbloquear al Frontend.
- `api-tests/`: Pruebas de endpoints, rangos configurables y permisos de los 4 roles.
- `e2e/`: Flujos automatizados de interfaz de usuario.
