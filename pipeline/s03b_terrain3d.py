"""Шаг 3b. Широкая подложка рельефа для 3D-режима веб-карты (только визуализация, в расчётах не участвует).

Расчётный DEM (s03) обрезан по сетке проекта; если отдавать в 3D только его, на краю сетки
возникает «стена». Здесь собирается мозаика Copernicus DEM GLO-30 с запасом ±1° вокруг района,
загрубляется до ~60 м (для 3D этого достаточно) и сохраняется в web/rasters/dem_terrain.tif (EPSG:4326, float32).
"""
import os

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.merge import merge

from config import DEM_DIR, WEB_DATA
from grid import bbox_lonlat
from s03_dem import URL

os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")


def main():
    a, b, c, d = bbox_lonlat()
    lats = range(int(np.floor(b)), int(np.floor(d)) + 2)       # +1 тайл к северу (район у 45° с. ш.)
    lons = range(int(np.floor(a)), int(np.floor(c)) + 1)
    local = []
    for lat in lats:
        for lon in lons:
            u = URL.format(lat=lat, lon=lon)
            p = DEM_DIR / u.rsplit("/", 1)[1]
            if not p.exists():
                print("загрузка", p.name, flush=True)
                try:
                    with rasterio.open(u) as src:
                        prof = src.profile
                        prof.update(driver="GTiff", compress="deflate")
                        with rasterio.open(p, "w", **prof) as ds:
                            ds.write(src.read())
                except Exception as e:  # noqa — тайла может не быть (океан/нет покрытия)
                    print("  нет тайла", e)
                    continue
            local.append(p)
    srcs = [rasterio.open(p) for p in local]
    res = (1 / 1800, 1 / 1800)  # ~2 угл. сек ≈ 60 м
    mosaic, tr = merge(srcs, res=res, resampling=Resampling.average)
    for s in srcs:
        s.close()
    out = WEB_DATA / "rasters" / "dem_terrain.tif"
    out.parent.mkdir(parents=True, exist_ok=True)
    prof = dict(driver="GTiff", width=mosaic.shape[2], height=mosaic.shape[1], count=1, dtype="float32",
                crs="EPSG:4326", transform=tr, nodata=-32767, compress="deflate", tiled=True,
                blockxsize=512, blockysize=512)
    with rasterio.open(out, "w", **prof) as ds:
        ds.write(mosaic[0].astype("float32"), 1)
        ds.build_overviews([2, 4, 8, 16], Resampling.average)
    print("сохранено", out, mosaic.shape)


if __name__ == "__main__":
    main()
