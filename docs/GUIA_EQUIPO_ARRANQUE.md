# Guía de Arranque Rápido — Frontend y QA (SkyGrid Monitor)

Este documento explica paso a paso qué debe hacer cada integrante **ahora mismo** para clonar el proyecto, crear su rama de trabajo sin generar conflictos y arrancar el Día 1 con ayuda de IA.

---

## Paso 1 (Para ambos): Clonar el repositorio y ubicarse en `dev`

Abran su terminal (en la carpeta donde guardan sus proyectos) y ejecuten:

```bash
git clone https://github.com/diegohdz3/skygrid-monitor.git
cd skygrid-monitor
git checkout dev
git pull origin dev
```

> **Importante:** Nunca trabajen directo sobre `main` ni directo sobre `dev`. Cada quien trabajará en sus propias ramas `feat/...` y solo tocará su carpeta asignada para evitar conflictos en Git.

---

## Instrucciones para el Integrante de FRONTEND

### 1. Crea y publica tu primera rama
Ejecuta estos comandos en la raíz del proyecto (`skygrid-monitor`):

```bash
git checkout -b feat/frontend-setup
git push -u origin feat/frontend-setup
```

### 2. Tu zona de trabajo exclusiva
* Trabaja **únicamente dentro de la carpeta `frontend/`**.
* Lee `docs/contrato-api.yaml`: ahí ya están definidas las rutas y estructuras JSON que devolverá el Backend.

### 3. Con qué empezar hoy (Día 1) usando tu agente de IA
Pásale este contexto inicial a tu IA para arrancar sin esperar al Backend:
1. Inicializar proyecto dentro de `frontend/` (**React + Vite + Tailwind CSS**).
2. Instalar librerías clave:
   * Mapa 2D: `leaflet` y `react-leaflet`
   * Visor 3D del terreno: `three`, `@types/three`, `@react-three/fiber`, `@react-three/drei`
   * Gráficas y exportación PDF/Imagen: `recharts` (o `chart.js`), `html2canvas`, `jspdf`
3. Crear un servicio API cliente que lea `VITE_API_URL` (por ahora usando datos mock basados en `docs/contrato-api.yaml` hasta que QA suba los mocks o Backend publique endpoints).
4. Construir hoy:
   * **RF-10:** Pantalla de Login + Layout con barra lateral según los 4 roles (`admin`, `tecnico`, `analista`, `consulta`).
   * **RF-01 y RF-03:** Vista de Mapa 2D interactivo mostrando estaciones y polígonos de estudio.

### 4. Cómo guardar y subir tus avances
```bash
git add frontend/
git commit -m "feat(frontend): initialize React Vite app with base layout and 2D map"
git push
```

---

## Instrucciones para el Integrante de TESTER / QA

### 1. Crea y publica tu primera rama
Ejecuta estos comandos en la raíz del proyecto (`skygrid-monitor`):

```bash
git checkout -b feat/qa-datasets
git push -u origin feat/qa-datasets
```

### 2. Tu zona de trabajo exclusiva
* Trabaja **únicamente dentro de la carpeta `qa/`**.
* Lee `docs/contrato-api.yaml` y el PDF de requerimientos (`RF-01` al `RF-10`).

### 3. Con qué empezar hoy (Día 1) usando tu agente de IA
Tu trabajo hoy es crítico porque **tus archivos desbloquean tanto a Frontend como a Backend**:
1. Crear `qa/datasets/` con archivos de prueba realistas generados con IA:
   * `estaciones_validas.csv` (10 estaciones con código, nombre, latitud, longitud en una misma región y elevación m.s.n.m.).
   * `mediciones_contaminantes.csv` (registros por fecha/hora de `PM2.5`, `PM10`, `NO2`, `SO2`, `CO`, `O3` asociados a las estaciones).
   * `mediciones_invalidas.csv` (valores negativos, texto en campos numéricos, coordenadas fuera de `[-90, 90]` para probar las validaciones `RF-01.6` y `RF-04.10`).
   * `variables_meteorologicas.csv` (temperatura °C, velocidad en `m/s` o `km/h`, dirección del viento `0-360°`).
   * `zonas_estudio.geojson` (2 o 3 polígonos válidos de zonas de monitoreo).
   * `terreno_dem_sample.json` o `.csv` / `.tif` (matriz de elevación topográfica para probar el modelo 3D `RF-02`).
2. Crear `qa/mocks/` con respuestas JSON de ejemplo fieles a `docs/contrato-api.yaml` para que Frontend pueda pintar mapas y gráficas desde hoy.
3. Inicializar en `qa/` la estructura de pruebas (**Playwright** para E2E y **Pytest/Postman** para API) y armar la matriz de pruebas de los 4 roles.

### 4. Cómo guardar y subir tus avances
```bash
git add qa/
git commit -m "test(qa): add sample CSV, GeoJSON, DEM datasets and API mocks"
git push
```

---

## Reglas rápidas de Git para todo el equipo

1. **Una tarea = una rama nueva desde `dev`:**
   Cuando termines una rama y se integre (Pull Request) en GitHub hacia `dev`, vuelve a actualizar tu `dev` local antes de abrir la siguiente:
   ```bash
   git checkout dev
   git pull origin dev
   git checkout -b feat/<tu-rol>-<nueva-tarea>
   ```
2. **Respeta las carpetas:**
   * Backend solo edita `backend/` (y `docs/contrato-api.yaml` avisando al grupo).
   * Frontend solo edita `frontend/`.
   * QA solo edita `qa/`.
3. **Si necesitan un cambio en un JSON de la API:** Avísense en el chat del equipo para actualizar primero `docs/contrato-api.yaml`.
