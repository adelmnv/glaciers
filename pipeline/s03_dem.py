"""Шаг 3. Copernicus DEM GLO-30 (AWS Open Data) -> общая сетка 10 м: высота, уклон, экспозиция, отмывка.

Важно: DEM — рельеф поверхности 2011–2015 гг., не батиметрия и не актуальная поверхность ледника.
Выход: work/dem/dem.tif (float32: elev, slope_deg, aspect_deg, hillshade)
"""
import os

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.merge import merge

from config import DEM_DIR, CRS
from grid import grid, warp_to_grid, bbox_lonlat

os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

URL = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM/"
       "Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM.tif")


def main():
    a, b, c, d = bbox_lonlat()
    tiles = [URL.format(lat=lat, lon=lon)
             for lat in range(int(np.floor(b)), int(np.floor(d)) + 1)
             for lon in range(int(np.floor(a)), int(np.floor(c)) + 1)]
    print("тайлы DEM:", tiles)
    local = []
    for u in tiles:
        p = DEM_DIR / u.rsplit("/", 1)[1]
        if not p.exists():
            with rasterio.open(u) as src:
                prof = src.profile
                prof.update(driver="GTiff", compress="deflate")
                with rasterio.open(p, "w", **prof) as ds:
                    ds.write(src.read())
        local.append(p)
    srcs = [rasterio.open(p) for p in local]
    mosaic, tr = merge(srcs)
    prof = srcs[0].profile
    prof.update(width=mosaic.shape[2], height=mosaic.shape[1], transform=tr, driver="GTiff")
    mpath = DEM_DIR / "dem_wgs84_mosaic.tif"
    with rasterio.open(mpath, "w", **prof) as ds:
        ds.write(mosaic)
    with rasterio.open(mpath) as src:
        elev = warp_to_grid(src, resampling=Resampling.cubic, nodata=-32767)
    transform, w, h = grid()
    gy, gx = np.gradient(elev, 10.0)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    aspect = (np.degrees(np.arctan2(-gx, gy)) + 360) % 360   # 0 = север (ось Y вверх)
    # отмывка, солнце: азимут 315, высота 45
    az, alt = np.radians(315), np.radians(45)
    sl, asp = np.radians(slope), np.arctan2(-gx, gy)
    hs = np.sin(alt) * np.cos(sl) + np.cos(alt) * np.sin(sl) * np.cos(az - asp)
    hs = np.clip(hs, 0, 1)
    prof = dict(driver="GTiff", width=w, height=h, count=4, dtype="float32", crs=CRS, transform=transform,
                compress="deflate", tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open(DEM_DIR / "dem.tif", "w", **prof) as ds:
        for i, (arr, name) in enumerate([(elev, "elev"), (slope, "slope"), (aspect, "aspect"), (hs, "hillshade")], 1):
            ds.write(arr.astype("float32"), i)
            ds.set_band_description(i, name)
    print("высоты м: min", float(np.nanmin(elev)), "max", float(np.nanmax(elev)))


if __name__ == "__main__":
    main()
