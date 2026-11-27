"""Шаг 10. Подготовка данных для веб-платформы.

* Растры для тайлового сервера (uint8 GeoTIFF с обзорами): true color и ложные цвета S2 по годам,
  Landsat true color, вероятность ледника, отмывка, DEM (float32 для 3D-тайлов terrarium).
* Векторы GeoJSON (WGS84): водосбор, RGI 7, ледники модели по годам, озёра.
* SQLite: сцены, ледники, ряды площадей (S2-U-Net и Landsat-NDSI), озёра, эксперименты, источники.
"""
import json
import shutil
import sqlite3

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling

from config import (WEB_DATA, DB_PATH, S2_DIR, LS_DIR, PRED_DIR, DEM_DIR, WATERSHED, RGI7, PROJECT,
                    S2_YEARS, LS_YEARS, CRS, LABELS_DIR)
from features import load_s2
from grid import rgi_gdf, watershed_gdf

R = WEB_DATA / "rasters"
V = WEB_DATA / "vectors"
R.mkdir(exist_ok=True)
V.mkdir(exist_ok=True)


def stretch(a, lo, hi):
    return (np.clip((a - lo) / (hi - lo), 0, 1) ** (1 / 1.2) * 254 + 1).astype("uint8")


def write_u8(path, arrs, profile, nodata_mask=None):
    prof = dict(driver="GTiff", width=profile["width"], height=profile["height"], count=len(arrs),
                dtype="uint8", crs=profile["crs"], transform=profile["transform"], compress="deflate",
                tiled=True, blockxsize=512, blockysize=512, nodata=0)
    with rasterio.open(path, "w", **prof) as ds:
        for i, a in enumerate(arrs, 1):
            a = a.copy()
            if nodata_mask is not None:
                a[nodata_mask] = 0
            ds.write(a, i)
        ds.build_overviews([2, 4, 8, 16], Resampling.average)


def export_rasters():
    for y in S2_YEARS:
        if not (S2_DIR / f"s2_{y}.tif").exists():
            continue
        b, scl, src, prof = load_s2(y)
        nod = scl == 0
        write_u8(R / f"s2rgb_{y}.tif", [stretch(b["B04"], 0.0, 0.45), stretch(b["B03"], 0.0, 0.45),
                                        stretch(b["B02"], 0.0, 0.45)], prof, nod)
        write_u8(R / f"s2swir_{y}.tif", [stretch(b["B11"], 0.0, 0.5), stretch(b["B08"], 0.0, 0.6),
                                         stretch(b["B04"], 0.0, 0.45)], prof, nod)
        if (PRED_DIR / f"prob_{y}.tif").exists():
            with rasterio.open(PRED_DIR / f"prob_{y}.tif") as ds:
                p = ds.read(1)
            write_u8(R / f"prob_{y}.tif", [np.maximum(p, 1)], prof, nod)
    for y in LS_YEARS:
        p = LS_DIR / f"ls_{y}.tif"
        if not p.exists():
            continue
        with rasterio.open(p) as ds:
            a = ds.read().astype("float32") / 1e4
            prof = ds.profile
        nod = a[6] * 1e4 == 0
        write_u8(R / f"lsrgb_{y}.tif", [stretch(a[2], 0, 0.45), stretch(a[1], 0, 0.45), stretch(a[0], 0, 0.45)],
                 prof, nod)
    with rasterio.open(DEM_DIR / "dem.tif") as ds:
        d = ds.read()
        prof = ds.profile
    write_u8(R / "hillshade.tif", [(d[3] * 254 + 1).astype("uint8")], prof)
    # DEM float с обзорами для 3D
    p2 = dict(prof)
    p2.update(count=1, dtype="float32", nodata=-9999)
    with rasterio.open(R / "dem.tif", "w", **p2) as ds:
        ds.write(d[0], 1)
        ds.build_overviews([2, 4, 8, 16], Resampling.average)


def export_vectors():
    ws = gpd.read_file(WATERSHED)
    ws_m = ws.to_crs(CRS)
    ws["area_km2"] = ws_m.area / 1e6
    ws.to_file(V / "watershed.geojson", driver="GeoJSON")
    rgi = rgi_gdf()
    inws = pd.read_csv(PRED_DIR / "rgi_in_ws.csv") if (PRED_DIR / "rgi_in_ws.csv").exists() else None
    if inws is not None:
        rgi = rgi.merge(inws, on="rgi_id", how="left")
    keep = ["rgi_id", "glims_id", "glac_name", "area_km2", "zmin_m", "zmax_m", "zmed_m", "slope_deg",
            "aspect_deg", "src_date", "cenlon", "cenlat", "primeclass", "in_ws", "geometry"]
    rgi = rgi[[c for c in keep if c in rgi.columns]]
    rgi.to_crs("EPSG:4326").to_file(V / "rgi7.geojson", driver="GeoJSON")
    for f in PRED_DIR.glob("glaciers_*.geojson"):
        shutil.copy(f, V / f.name)
    for f in PRED_DIR.glob("lakes*.geojson"):
        shutil.copy(f, V / f.name)
    return rgi


def export_db(rgi):
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    # ледники
    g = pd.DataFrame(rgi.drop(columns="geometry"))
    g.to_sql("glacier", con, index=False)
    # ряды площадей
    frames = []
    if (PRED_DIR / "glacier_areas.csv").exists():
        frames.append(pd.read_csv(PRED_DIR / "glacier_areas.csv"))
    if (PRED_DIR / "landsat_areas.csv").exists():
        frames.append(pd.read_csv(PRED_DIR / "landsat_areas.csv"))
    if frames:
        pd.concat(frames).to_sql("glacier_area", con, index=False)
    if (PRED_DIR / "landsat_total.csv").exists():
        pd.read_csv(PRED_DIR / "landsat_total.csv").to_sql("landsat_scene", con, index=False)
    # сцены S2
    rows = []
    for y in S2_YEARS:
        p = S2_DIR / f"s2_{y}.json"
        if p.exists():
            m = json.loads(p.read_text(encoding="utf-8"))
            for s in m["scenes"]:
                rows.append(dict(year=y, item_id=s["item_id"], datetime=s["datetime"], pixels=s["pixels"],
                                 processing_baseline=s.get("processing_baseline"), cloud_left=m["cloud_left"]))
    pd.DataFrame(rows).to_sql("s2_scene", con, index=False)
    if (PRED_DIR / "lake_areas.csv").exists():
        pd.read_csv(PRED_DIR / "lake_areas.csv").to_sql("lake_area", con, index=False)
    if (PRED_DIR / "lakes.geojson").exists():
        lk = gpd.read_file(PRED_DIR / "lakes.geojson")
        lk["lon"] = lk.geometry.centroid.x
        lk["lat"] = lk.geometry.centroid.y
        pd.DataFrame(lk.drop(columns="geometry")).to_sql("lake", con, index=False)
    exp = PROJECT / "docs" / "experiments.json"
    if exp.exists():
        e = json.loads(exp.read_text(encoding="utf-8"))
        rows = []
        for name, info in e.items():
            for test, m in info.get("metrics", {}).items():
                rows.append(dict(model=name, test=test, IoU=m["IoU"], Dice=m["Dice"], precision=m["precision"],
                                 recall=m["recall"], IoU_lo=m["IoU_CI95"][0], IoU_hi=m["IoU_CI95"][1],
                                 n_blocks=m["n_blocks"]))
        pd.DataFrame(rows).to_sql("model_metric", con, index=False)
        (WEB_DATA / "experiments.json").write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")
    con.commit()
    con.close()
    print("SQLite:", DB_PATH)


if __name__ == "__main__":
    export_rasters()
    r = export_vectors()
    export_db(r)
