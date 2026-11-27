"""Шаг 4. Длинный ряд Landsat Collection 2 Level-2 (Landsat 5/7/8/9) с 1989 г., 30 м.

Источник: Microsoft Planetary Computer (STAC, анонимная подпись URL).
Для каждого года конца сезона абляции оцениваются кандидаты по QA_PIXEL в нашей рамке:
облака/тени, снег вне буфера RGI, нет данных (у Landsat 7 после 2003 — полосы SLC-off).
Берётся лучшая сцена; каналы пересчитываются в отражение (scale 2.75e-5, offset -0.2).

Выход: work/landsat/ls_<год>.tif (blue, green, red, nir, swir1, swir2 *10000 uint16, QA-флаг) + json.
"""
import json
import os
import sys

import numpy as np
import pandas as pd
import planetary_computer as pc
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from pystac_client import Client

from config import PC_STAC, LS_DIR, LS_YEARS, S2_SEASON, CRS
from grid import bbox_lonlat, grid, warp_to_grid, rgi_gdf, watershed_mask

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "5")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")

RES = 30
BANDS = [("blue", "blue"), ("green", "green"), ("red", "red"), ("nir08", "nir"), ("swir16", "swir1"), ("swir22", "swir2")]


def qa_flags(qa):
    """Облако = бит 3 (cloud) с высокой достоверностью (биты 8–9 == 3) или cirrus высокой достоверности.
    Биты «dilated cloud» и «cloud shadow» не используются: в горах они массово срабатывают
    на тени рельефа и яркий снег (проверено: до 35% «облачных» пикселей в ясных сценах)."""
    qa = qa.astype("uint16")
    fill = (qa & 1) > 0
    cloud_hi = (((qa >> 3) & 1) == 1) & (((qa >> 8) & 3) == 3)
    cirrus_hi = ((qa >> 14) & 3) == 3
    snow = (qa >> 5) & 1
    return fill | (qa == 0), (cloud_hi | cirrus_hi), snow.astype(bool)


def main(years=None):
    client = Client.open(PC_STAC, modifier=pc.sign_inplace)
    bbox = bbox_lonlat()
    transform, w, h = grid(RES)
    rgi = rgi_gdf()
    rgi_buf = rasterize([(g, 1) for g in rgi.geometry.buffer(300)], out_shape=(h, w),
                        transform=transform, dtype="uint8").astype(bool)
    ws = watershed_mask(RES).astype(bool)
    rows = []
    for year in (years or LS_YEARS):
        dst = LS_DIR / f"ls_{year}.tif"
        if dst.exists():
            print("есть", dst.name)
            continue
        dt = f"{year}-{S2_SEASON[0]}/{year}-{S2_SEASON[1]}"
        items = list(client.search(collections=["landsat-c2-l2"], bbox=bbox, datetime=dt,
                                   query={"eo:cloud_cover": {"lt": 60}}).items())
        print(year, "кандидатов", len(items), flush=True)
        best = None
        for it in items:
            try:
                with rasterio.open(it.assets["qa_pixel"].href) as src:
                    qa = warp_to_grid(src, resampling=Resampling.nearest, res=RES, dtype="uint16", nodata=1)
            except Exception as e:  # noqa
                print("  ошибка", it.id, e)
                continue
            fill, cloud, snow = qa_flags(qa)
            valid = ~fill & ws
            if valid.sum() < 0.5 * ws.sum():
                continue
            r = dict(item_id=it.id, year=year, datetime=it.properties["datetime"],
                     platform=it.properties.get("platform"),
                     nodata=float(1 - valid.sum() / ws.sum()),
                     cloud=float((cloud & valid).sum() / valid.sum()),
                     snow_out=float((snow & valid & ~rgi_buf).sum() / max(1, (valid & ~rgi_buf).sum())))
            r["score"] = r["cloud"] * 2 + r["snow_out"] + r["nodata"] * 3
            rows.append(r)
            print("  ", it.id, r["platform"], round(r["score"], 3), flush=True)
            if best is None or r["score"] < best[0]["score"]:
                best = (r, it)
        if best is None:
            print("  нет пригодных сцен")
            continue
        r, it = best
        it = pc.sign(it)
        arrs = []
        for key, short in BANDS:
            with rasterio.open(it.assets[key].href) as src:
                a = warp_to_grid(src, resampling=Resampling.nearest, res=RES, dtype="float32")
            nod = a == 0
            refl = a * 2.75e-5 - 0.2
            refl[nod] = np.nan
            arrs.append(np.nan_to_num(np.clip(refl, 0.0001, 6.5) * 10000, nan=0).astype("uint16"))
        with rasterio.open(it.assets["qa_pixel"].href) as src:
            qa = warp_to_grid(src, resampling=Resampling.nearest, res=RES, dtype="uint16", nodata=1)
        fill, cloud, snow = qa_flags(qa)
        flag = np.where(fill, 0, np.where(cloud, 2, np.where(snow, 3, 1))).astype("uint16")
        prof = dict(driver="GTiff", width=w, height=h, count=7, dtype="uint16", crs=CRS, transform=transform,
                    compress="deflate", predictor=2, tiled=True, blockxsize=256, blockysize=256, nodata=0)
        with rasterio.open(dst, "w", **prof) as ds:
            for i, a in enumerate(arrs, 1):
                ds.write(a, i)
                ds.set_band_description(i, BANDS[i - 1][1])
            ds.write(flag, 7)
            ds.set_band_description(7, "QA(0 нет,1 ясно,2 облако,3 снег)")
        (LS_DIR / f"ls_{year}.json").write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
        print("  сохранено", dst.name, r["item_id"], flush=True)
    if rows:
        p = LS_DIR / "landsat_candidates.csv"
        old = pd.read_csv(p) if p.exists() else pd.DataFrame()
        pd.concat([old, pd.DataFrame(rows)]).to_csv(p, index=False)


if __name__ == "__main__":
    ys = [int(a) for a in sys.argv[1:]] or None
    main(ys)
