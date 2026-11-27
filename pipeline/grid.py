"""Единая сетка анализа: рамка водосбора + буфер в UTM 44N, шаг 10 м."""
import json
import math

import geopandas as gpd
import numpy as np
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling
from rasterio.features import rasterize

from config import WATERSHED, CRS, RES, BUFFER_M, RGI7


def watershed_gdf():
    return gpd.read_file(WATERSHED).to_crs(CRS)


def grid(res=RES):
    """Возвращает (transform, width, height) общей сетки."""
    ws = watershed_gdf()
    minx, miny, maxx, maxy = ws.total_bounds
    minx = math.floor((minx - BUFFER_M) / 100) * 100
    miny = math.floor((miny - BUFFER_M) / 100) * 100
    maxx = math.ceil((maxx + BUFFER_M) / 100) * 100
    maxy = math.ceil((maxy + BUFFER_M) / 100) * 100
    w = int(round((maxx - minx) / res))
    h = int(round((maxy - miny) / res))
    return from_origin(minx, maxy, res, res), w, h


def bbox_lonlat(pad_deg=0.01):
    ws = gpd.read_file(WATERSHED)
    a, b, c, d = ws.total_bounds
    return [a - pad_deg - 0.02, b - pad_deg - 0.015, c + pad_deg + 0.02, d + pad_deg + 0.015]


def warp_to_grid(src, band=1, resampling=Resampling.bilinear, res=RES, dtype="float32", nodata=0):
    """Читает только нужные блоки (удалённого COG) через WarpedVRT в общую сетку."""
    from rasterio.vrt import WarpedVRT
    transform, w, h = grid(res)
    with WarpedVRT(src, crs=CRS, transform=transform, width=w, height=h,
                   resampling=resampling,
                   src_nodata=src.nodata if src.nodata is not None else nodata,
                   nodata=nodata) as vrt:
        return vrt.read(band).astype(dtype)


def watershed_mask(res=RES):
    transform, w, h = grid(res)
    ws = watershed_gdf()
    return rasterize([(g, 1) for g in ws.geometry], out_shape=(h, w), transform=transform, dtype="uint8")


def rgi_gdf(clip_to_grid=True):
    g = gpd.read_file(RGI7).to_crs(CRS)
    g["geometry"] = g.geometry.buffer(0)
    if clip_to_grid:
        transform, w, h = grid()
        from shapely.geometry import box
        minx, maxy = transform.c, transform.f
        bb = box(minx, maxy - h * RES, minx + w * RES, maxy)
        g = g[g.intersects(bb)].copy()
    return g


def rgi_mask(res=RES):
    transform, w, h = grid(res)
    g = rgi_gdf()
    return rasterize([(geom, 1) for geom in g.geometry], out_shape=(h, w), transform=transform, dtype="uint8")
