import io
from typing import Any
import numpy as np
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from scipy.spatial.distance import cdist

from app.db.models import PollutantConfig

COLOR_SCALE = {
    "good": {"label": "Bueno", "hex": "#22c55e", "rgb": (34, 197, 94)},
    "moderate": {"label": "Moderado", "hex": "#eab308", "rgb": (234, 179, 8)},
    "unhealthy": {"label": "Insalubre", "hex": "#f97316", "rgb": (249, 115, 22)},
    "critical": {"label": "Crítico / Riesgo Alto", "hex": "#ef4444", "rgb": (239, 68, 68)},
}


def classify_value(value: float, cfg: PollutantConfig) -> dict[str, Any]:
    """RF-06.3 y RF-07.2: Clasifica una concentración según umbrales configurables."""
    if value >= cfg.critical_threshold:
        level = "critical"
    elif value >= cfg.unhealthy_threshold:
        level = "unhealthy"
    elif value >= cfg.moderate_threshold:
        level = "moderate"
    else:
        level = "good"
    meta = COLOR_SCALE[level]
    return {
        "level": level,
        "label": meta["label"],
        "color_hex": meta["hex"],
        "rgb": meta["rgb"],
    }


def interpolate_idw(
    station_lons: np.ndarray,
    station_lats: np.ndarray,
    station_vals: np.ndarray,
    grid_lons: np.ndarray,
    grid_lats: np.ndarray,
    power: float = 2.0,
) -> np.ndarray:
    """
    RF-06.7: Interpolación espacial IDW (Inverse Distance Weighting).
    Retorna matriz (rows, cols) con concentraciones estimadas.
    """
    rows, cols = grid_lons.shape
    pts_obs = np.column_stack((station_lons, station_lats))
    pts_grid = np.column_stack((grid_lons.ravel(), grid_lats.ravel()))

    dists = cdist(pts_grid, pts_obs, metric="euclidean")
    weights = 1.0 / np.power(dists + 1e-9, power)
    preds = np.sum(weights * station_vals[None, :], axis=1) / np.sum(weights, axis=1)
    return preds.reshape((rows, cols))


def _spherical_variogram(h: np.ndarray, nugget: float, sill: float, rng: float) -> np.ndarray:
    rng_safe = max(rng, 1e-6)
    ratio = np.clip(h / rng_safe, 0.0, 1.0)
    gamma = nugget + (sill - nugget) * (1.5 * ratio - 0.5 * np.power(ratio, 3))
    return np.where(h == 0.0, 0.0, gamma)


def interpolate_kriging(
    station_lons: np.ndarray,
    station_lats: np.ndarray,
    station_vals: np.ndarray,
    grid_lons: np.ndarray,
    grid_lats: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """
    RF-06.7: Ordinary Kriging geoestadístico con semivariograma esférico.
    Retorna (concentration_grid, variance_grid).
    """
    n = len(station_vals)
    rows, cols = grid_lons.shape
    if n == 1:
        return np.full((rows, cols), float(station_vals[0])), np.zeros((rows, cols))

    pts_obs = np.column_stack((station_lons, station_lats))
    pts_grid = np.column_stack((grid_lons.ravel(), grid_lats.ravel()))

    obs_dists = cdist(pts_obs, pts_obs, metric="euclidean")
    max_dist = float(np.max(obs_dists))
    rng = max(max_dist * 0.85, 0.02)
    variance = float(np.var(station_vals))
    sill = max(variance, 1.0)
    nugget = sill * 0.05

    gamma_obs = _spherical_variogram(obs_dists, nugget, sill, rng)
    # Sistema de Ordinary Kriging (N+1 x N+1) con multiplicador de Lagrange
    K = np.ones((n + 1, n + 1), dtype=float)
    K[:n, :n] = gamma_obs + np.eye(n) * 1e-6
    K[n, n] = 0.0

    grid_dists = cdist(pts_grid, pts_obs, metric="euclidean")
    gamma_grid = _spherical_variogram(grid_dists, nugget, sill, rng)

    m = pts_grid.shape[0]
    rhs = np.ones((n + 1, m), dtype=float)
    rhs[:n, :] = gamma_grid.T

    sol = np.linalg.solve(K, rhs)  # (N+1, M)
    weights = sol[:n, :]
    lagrange = sol[n, :]

    preds = (weights.T @ station_vals)
    # Acotar suavemente a un margen físico razonable (>= 0)
    preds = np.maximum(preds, 0.0)
    krig_var = np.maximum(np.sum(weights * rhs[:n, :], axis=0) + lagrange, 0.0)

    return preds.reshape((rows, cols)), krig_var.reshape((rows, cols))


def render_pollution_map_png(
    grid: np.ndarray,
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    stations: list[dict[str, Any]],
    cfg: PollutantConfig,
    pollutant: str,
    method: str,
) -> bytes:
    """RF-06.9: Renderiza el mapa interpolado + estaciones reales en una imagen PNG descargable."""
    img_w, img_h = 760, 560
    map_x0, map_y0, map_w, map_h = 50, 65, 470, 430
    img = Image.new("RGB", (img_w, img_h), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    rows, cols = grid.shape
    surface = Image.new("RGB", (cols, rows))
    surf_px = surface.load()
    for r in range(rows):
        for c in range(cols):
            # Invertir eje vertical: r=rows-1 es max_lat (arriba)
            val = float(grid[rows - 1 - r, c])
            meta = classify_value(val, cfg)
            surf_px[c, r] = meta["rgb"]

    surface_resized = surface.resize((map_w, map_h), resample=Image.Resampling.BILINEAR)
    img.paste(surface_resized, (map_x0, map_y0))
    draw.rectangle([map_x0, map_y0, map_x0 + map_w, map_y0 + map_h], outline=(226, 232, 240), width=2)

    # Título
    draw.text(
        (map_x0, 20),
        f"SkyGrid Monitor - Mapa Espacial {pollutant} ({method.upper()})",
        fill=(248, 250, 252),
    )
    draw.text(
        (map_x0, 40),
        "Superficie coloreada = Estimacion interpolada | Circulos blancos = Medicion real en estacion",
        fill=(148, 163, 184),
    )

    # Dibujar estaciones reales encima (distinción clara medición real vs estimada)
    lon_span = max(max_lon - min_lon, 1e-6)
    lat_span = max(max_lat - min_lat, 1e-6)
    for st in stations:
        u = (st["longitude"] - min_lon) / lon_span
        v = (st["latitude"] - min_lat) / lat_span
        if 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0:
            px = int(map_x0 + u * map_w)
            py = int(map_y0 + (1.0 - v) * map_h)
            draw.ellipse([px - 8, py - 8, px + 8, py + 8], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
            draw.text((px + 10, py - 6), f"{st['station_code']} ({st['value']})", fill=(255, 255, 255))

    # Panel lateral de leyenda y umbrales
    lx = map_x0 + map_w + 25
    ly = map_y0
    draw.text((lx, ly), f"Escala ({cfg.default_unit})", fill=(248, 250, 252))
    legend_rows = [
        ("good", f"< {cfg.moderate_threshold}"),
        ("moderate", f"{cfg.moderate_threshold} - {cfg.unhealthy_threshold}"),
        ("unhealthy", f"{cfg.unhealthy_threshold} - {cfg.critical_threshold}"),
        ("critical", f">= {cfg.critical_threshold}"),
    ]
    for idx, (key, rng_txt) in enumerate(legend_rows):
        ry = ly + 30 + idx * 36
        rgb = COLOR_SCALE[key]["rgb"]
        draw.rectangle([lx, ry, lx + 20, ry + 20], fill=rgb, outline=(255, 255, 255))
        draw.text((lx + 28, ry + 3), f"{COLOR_SCALE[key]['label']}: {rng_txt}", fill=(226, 232, 240))

    draw.text(
        (map_x0, map_y0 + map_h + 15),
        f"Bounds: Lat [{min_lat:.4f}, {max_lat:.4f}] | Lon [{min_lon:.4f}, {max_lon:.4f}]",
        fill=(148, 163, 184),
    )

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def render_map_pdf(
    png_bytes: bytes,
    title: str,
    stats: dict[str, Any],
    stations: list[dict[str, Any]],
    unit: str,
) -> bytes:
    """RF-06.9: Exporta el mapa de contaminación con tabla de estaciones reales a PDF."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [
        Paragraph(title, styles["Title"]),
        Paragraph(
            "Nota metodológica: El mapa combina mediciones puntuales reales registradas en estaciones "
            "con estimaciones continuas obtenidas por interpolación espacial.",
            styles["Normal"],
        ),
        Spacer(1, 0.18 * inch),
        RLImage(io.BytesIO(png_bytes), width=6.3 * inch, height=4.6 * inch),
        Spacer(1, 0.18 * inch),
        Paragraph(
            f"Estadísticas superficie estimada: Mín = {stats['estimated_min']} {unit} | "
            f"Prom = {stats['estimated_avg']} {unit} | Máx = {stats['estimated_max']} {unit}",
            styles["Heading4"],
        ),
        Spacer(1, 0.1 * inch),
    ]

    table_data = [["Código", "Estación (Medición Real)", "Valor", "Unidad", "Nivel"]]
    for st in stations:
        table_data.append(
            [
                st["station_code"],
                st["station_name"],
                str(st["value"]),
                unit,
                st["classification"]["label"],
            ]
        )
    tbl = Table(table_data, hAlign="LEFT")
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.lightgrey]),
            ]
        )
    )
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()


def render_tabular_report_pdf(title: str, subtitle: str, headers: list[str], rows: list[list[str]]) -> bytes:
    """RF-09: Genera un reporte PDF limpio con encabezados y tabla resumen."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [
        Paragraph(title, styles["Title"]),
        Paragraph(subtitle, styles["Normal"]),
        Spacer(1, 0.2 * inch),
    ]
    data = [headers] + (rows if rows else [["Sin registros en el rango seleccionado"] + [""] * (len(headers) - 1)])
    tbl = Table(data, hAlign="LEFT")
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
            ]
        )
    )
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()
