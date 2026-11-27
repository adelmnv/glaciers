"""GlacierWatch Хоргос — API веб-ГИС (FastAPI).

Запуск: python -m uvicorn app:app --port 8000  (из папки backend)
Данные: C:\\glaciers_data\\web (готовит pipeline/s10_web_export.py)
"""
import io
import json
import math
import os
import sqlite3
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT

WEB = Path(os.environ.get("GW_DATA", r"C:\glaciers_data\web"))
RASTERS = WEB / "rasters"
VECTORS = WEB / "vectors"
DB = WEB / "glacierwatch.sqlite"
FRONT = Path(__file__).resolve().parents[1] / "frontend" / "dist"

app = FastAPI(title="GlacierWatch Хоргос API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])

EMPTY = None
R_EARTH = 6378137.0


def q(sql, args=()):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def tile_bounds(z, x, y):
    n = 2 ** z
    size = 2 * math.pi * R_EARTH / n
    minx = -math.pi * R_EARTH + x * size
    maxy = math.pi * R_EARTH - y * size
    return minx, maxy - size, minx + size, maxy


def empty_png():
    global EMPTY
    if EMPTY is None:
        b = io.BytesIO()
        Image.new("RGBA", (256, 256), (0, 0, 0, 0)).save(b, "PNG")
        EMPTY = b.getvalue()
    return EMPTY


@lru_cache(64)
def raster_bounds_3857(path):
    with rasterio.open(path) as src:
        from rasterio.warp import transform_bounds
        return transform_bounds(src.crs, "EPSG:3857", *src.bounds)


def read_tile(path, z, x, y, resampling=Resampling.bilinear, size=256):
    b = tile_bounds(z, x, y)
    rb = raster_bounds_3857(str(path))
    if b[0] > rb[2] or b[2] < rb[0] or b[1] > rb[3] or b[3] < rb[1]:
        return None
    with rasterio.open(path) as src:
        with WarpedVRT(src, crs="EPSG:3857", transform=from_bounds(*b, size, size), width=size, height=size,
                       resampling=resampling, nodata=src.nodata if src.nodata is not None else 0) as vrt:
            return vrt.read(), src.nodata


# ----- цветовые шкалы -----
def ice_cmap(p):
    """Вероятность ледника 0..255 -> RGBA (голубой, прозрачность по вероятности)."""
    p = p.astype("float32") / 255.0
    rgba = np.zeros(p.shape + (4,), "uint8")
    rgba[..., 0] = (40 + 60 * (1 - p)).astype("uint8")
    rgba[..., 1] = (140 + 80 * p).astype("uint8")
    rgba[..., 2] = 255
    rgba[..., 3] = (np.clip((p - 0.2) / 0.6, 0, 1) * 200).astype("uint8")
    return rgba


def png(rgba):
    b = io.BytesIO()
    Image.fromarray(rgba).save(b, "PNG", optimize=False, compress_level=3)
    return Response(b.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/tiles/{layer}/{z}/{x}/{y}.png")
def tiles(layer: str, z: int, x: int, y: int):
    if not layer.replace("_", "").isalnum():
        raise HTTPException(400, "bad layer")
    path = RASTERS / f"{layer}.tif"
    if not path.exists():
        raise HTTPException(404, "нет слоя")
    r = read_tile(path, z, x, y)
    if r is None:
        return Response(empty_png(), media_type="image/png")
    a, _ = r
    if layer.startswith("prob_"):
        return png(ice_cmap(a[0]))
    if a.shape[0] == 1:  # отмывка
        g = a[0]
        rgba = np.stack([g, g, g, np.where(g > 0, 255, 0).astype("uint8")], -1)
        return png(rgba)
    alpha = np.where(a.max(0) > 0, 255, 0).astype("uint8")
    return png(np.dstack([a[0], a[1], a[2], alpha]))


@app.get("/api/terrain/{z}/{x}/{y}.png")
def terrain(z: int, x: int, y: int):
    """Тайлы рельефа в кодировке Terrarium для 3D в MapLibre (Copernicus DEM GLO-30)."""
    # широкая подложка (s03b) без «стены» на краю района; иначе — расчётный DEM
    path = RASTERS / "dem_terrain.tif"
    if not path.exists():
        path = RASTERS / "dem.tif"
    r = read_tile(path, z, x, y, size=256)
    if r is None:
        h = np.zeros((256, 256), "float32") + 1500
    else:
        h = r[0][0].astype("float32")
        h[h <= -9000] = 1500
    v = h + 32768.0
    rr = np.floor(v / 256)
    gg = np.floor(v - rr * 256)
    bb = np.floor((v - np.floor(v)) * 256)
    rgb = np.dstack([rr, gg, bb]).clip(0, 255).astype("uint8")
    b = io.BytesIO()
    Image.fromarray(rgb).save(b, "PNG")
    return Response(b.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/vectors/{name}")
def vectors(name: str):
    p = VECTORS / name
    if not name.endswith(".geojson") or "/" in name or "\\" in name or not p.exists():
        raise HTTPException(404, "нет файла")
    return FileResponse(p, media_type="application/geo+json")


@app.get("/api/meta")
def meta():
    s2 = q("SELECT year, MIN(datetime) AS datetime, GROUP_CONCAT(item_id, ', ') AS items, MAX(cloud_left) AS cloud_left "
           "FROM s2_scene GROUP BY year ORDER BY year")
    ls = q("SELECT year, date, platform, item_id, reliable, nodata_frac, snow_out FROM landsat_scene ORDER BY year")
    ws = json.loads((VECTORS / "watershed.geojson").read_text(encoding="utf-8"))
    xs = [c[0] for f in ws["features"] for ring in f["geometry"]["coordinates"] for c in ring]
    ys = [c[1] for f in ws["features"] for ring in f["geometry"]["coordinates"] for c in ring]
    layers = sorted(p.stem for p in RASTERS.glob("*.tif"))
    return dict(s2=s2, landsat=ls, bounds=[min(xs), min(ys), max(xs), max(ys)], layers=layers,
                watershed_area_km2=ws["features"][0]["properties"].get("area_km2"),
                n_glaciers=q("SELECT COUNT(*) n FROM glacier")[0]["n"],
                n_glaciers_ws=q("SELECT COUNT(*) n FROM glacier WHERE in_ws=1")[0]["n"])


@app.get("/api/series/total")
def series_total(scope: str = Query("ws", pattern="^(ws|all)$")):
    cond = "WHERE g.in_ws=1" if scope == "ws" else ""
    rows = q(f"""SELECT a.year, a.source, SUM(a.area_km2) area_km2, SUM(a.area_min_km2) area_min_km2,
                SUM(a.area_max_km2) area_max_km2, AVG(a.nodata_frac) nodata_frac
                FROM glacier_area a JOIN glacier g ON g.rgi_id=a.rgi_id {cond}
                GROUP BY a.year, a.source ORDER BY a.year""")
    ls = {r["year"]: r for r in q("SELECT year, reliable, date, platform FROM landsat_scene")}
    for r in rows:
        if r["source"] == "Landsat-NDSI" and r["year"] in ls:
            r.update(reliable=bool(ls[r["year"]]["reliable"]), date=ls[r["year"]]["date"],
                     platform=ls[r["year"]]["platform"])
        else:
            r["reliable"] = (r["nodata_frac"] or 0) < 0.05
    rgi_total = q(f"SELECT SUM(area_km2) a FROM glacier g {cond}")[0]["a"]
    return dict(series=rows, rgi2002_km2=rgi_total)


@app.get("/api/glaciers")
def glaciers(y1: int = 2019, y2: int = 2026, scope: str = "ws"):
    """Контуры RGI 7 + изменение площади между двумя годами (S2-U-Net)."""
    gj = json.loads((VECTORS / "rgi7.geojson").read_text(encoding="utf-8"))
    ch = {r["rgi_id"]: r for r in change_rows(y1, y2)}
    feats = []
    for f in gj["features"]:
        p = f["properties"]
        if scope == "ws" and not p.get("in_ws"):
            continue
        c = ch.get(p["rgi_id"], {})
        p.update({k: c.get(k) for k in ("a1", "a2", "dA", "dA_pct", "status")})
        feats.append(f)
    return JSONResponse(dict(type="FeatureCollection", features=feats))


def change_rows(y1, y2):
    rows = q("""SELECT a.rgi_id, a.area_km2 a1, a.area_min_km2 lo1, a.area_max_km2 hi1, a.nodata_frac n1,
                       b.area_km2 a2, b.area_min_km2 lo2, b.area_max_km2 hi2, b.nodata_frac n2, g.glac_name, g.in_ws,
                       g.area_km2 rgi_area
                FROM glacier_area a JOIN glacier_area b ON a.rgi_id=b.rgi_id AND b.year=? AND b.source='S2-UNet'
                JOIN glacier g ON g.rgi_id=a.rgi_id
                WHERE a.year=? AND a.source='S2-UNet'""", (y2, y1))
    for r in rows:
        if r["n1"] > 0.05 or r["n2"] > 0.05:
            r.update(dA=None, dA_pct=None, status="нет данных (облака)")
            continue
        if r["a1"] == 0 and r["a2"] == 0:
            r.update(dA=0, dA_pct=None, status="лёд не обнаружен")
            continue
        r["dA"] = r["a2"] - r["a1"]
        r["dA_pct"] = 100 * r["dA"] / r["a1"] if r["a1"] > 0 else None
        unc = ((r["hi1"] - r["lo1"]) + (r["hi2"] - r["lo2"])) / 4  # полуразмах чувствительности ±1 пикс.
        r["uncertainty"] = unc
        if r["a1"] == 0:
            r["status"] = "появление льда"
        elif abs(r["dA"]) <= unc:
            r["status"] = "неубедительно (в пределах погрешности)"
        else:
            r["status"] = "сокращение" if r["dA"] < 0 else "увеличение"
    return rows


@app.get("/api/change")
def change(y1: int, y2: int, scope: str = "ws"):
    rows = [r for r in change_rows(y1, y2) if scope != "ws" or r["in_ws"]]
    ok = [r for r in rows if r["dA"] is not None]
    a1 = sum(r["a1"] for r in ok)
    a2 = sum(r["a2"] for r in ok)
    from collections import Counter
    return dict(y1=y1, y2=y2, n=len(rows), n_compared=len(ok), area1=a1, area2=a2,
                dA=a2 - a1, dA_pct=(100 * (a2 - a1) / a1) if a1 else None,
                status_counts=Counter(r["status"] for r in rows),
                rows=sorted(rows, key=lambda r: (r["dA"] if r["dA"] is not None else 1e9)))


@app.get("/api/glacier/{rgi_id}")
def glacier(rgi_id: str):
    g = q("SELECT * FROM glacier WHERE rgi_id=?", (rgi_id,))
    if not g:
        raise HTTPException(404, "нет ледника")
    s = q("SELECT year, source, area_km2, area_min_km2, area_max_km2, nodata_frac FROM glacier_area "
          "WHERE rgi_id=? ORDER BY year", (rgi_id,))
    return dict(glacier=g[0], series=s)


@app.get("/api/lakes")
def lakes():
    return q("SELECT * FROM lake ORDER BY area_last DESC")


@app.get("/api/lake/{lake_id}")
def lake(lake_id: str):
    l = q("SELECT * FROM lake WHERE lake_id=?", (lake_id,))
    if not l:
        raise HTTPException(404, "нет озера")
    return dict(lake=l[0], series=q("SELECT year, area_km2, observed FROM lake_area WHERE lake_id=? ORDER BY year",
                                    (lake_id,)))


@app.get("/api/experiments")
def experiments():
    p = WEB / "experiments.json"
    e = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for v in e.values():
        v.pop("history", None) if isinstance(v, dict) and False else None
    return e


@app.get("/api/sources")
def sources():
    p = WEB / "data_manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


class FrontFiles(StaticFiles):
    """Статика фронтенда: index.html не кэшируется (имена ассетов с хешем — кэшируются)."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path in ("", ".", "index.html") or path.endswith(".html"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


if FRONT.exists():
    app.mount("/", FrontFiles(directory=FRONT, html=True), name="front")
