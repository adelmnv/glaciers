"""Шаг 2. Загрузка выбранных сцен Sentinel-2 L2A в общую сетку (UTM 44N, 10 м).

Для каждого года берётся лучшая сцена (s01) и до двух запасных. Пиксели облаков/теней
лучшей сцены заполняются из запасной сцены, только если она не облачна в этом пикселе.
Происхождение каждого пикселя хранится в отдельном канале (0 — нет данных, 1 — основная, 2/3 — запасная).
Это короткое документированное окно, а не сезонная медиана.

Выход: work/s2/s2_<год>.tif — каналы B02,B03,B04,B05,B08,B11,B12 (отражение*10000, uint16),
       SCL, SRC (источник пикселя). Метаданные: work/s2/s2_<год>.json
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from rasterio.enums import Resampling
from pystac_client import Client

from config import S2_STAC, S2_COLLECTION, S2_DIR, S2_BANDS, S2_BAND_ORDER, CRS
from grid import grid, warp_to_grid

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "5")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")
os.environ.setdefault("GDAL_CACHEMAX", "512")

CLOUDY = [0, 3, 8, 9, 10]


def scale_offset(item, asset_key):
    """Масштаб и смещение BOA. В Earth Search при earthsearch:boa_offset_applied=True смещение −0.1
    (processing baseline ≥ 04.00) уже вычтено из DN, хотя raster:bands его по-прежнему указывает —
    повторно не применяем (проверено по сырым DN: медиана синего ~770 → 0.077)."""
    a = item.assets[asset_key]
    rb = a.extra_fields.get("raster:bands") or [{}]
    scale, offset = rb[0].get("scale", 1e-4), rb[0].get("offset", 0.0)
    if item.properties.get("earthsearch:boa_offset_applied"):
        offset = 0.0
    return scale, offset


def read_item(item):
    """Возвращает dict band->reflectance float32 и SCL."""
    out = {}

    def one(key_short):
        key, short = key_short
        with rasterio.open(item.assets[key].href) as src:
            native10 = abs(src.res[0] - 10) < 1
            arr = warp_to_grid(src, resampling=Resampling.nearest if native10 else Resampling.bilinear,
                               dtype="float32")
        sc, off = scale_offset(item, key)
        nod = arr == 0
        refl = arr * sc + off
        refl[nod] = np.nan
        return short, refl

    with ThreadPoolExecutor(4) as ex:
        for short, refl in ex.map(one, list(S2_BANDS.items())):
            out[short] = refl
    with rasterio.open(item.assets["scl"].href) as src:
        out["SCL"] = warp_to_grid(src, resampling=Resampling.nearest, dtype="uint8")
    return out


def main(years=None):
    sel = json.loads((S2_DIR / "scenes_selected.json").read_text(encoding="utf-8"))
    client = Client.open(S2_STAC)
    transform, w, h = grid()
    for year, recs in sel.items():
        if years and int(year) not in years:
            continue
        dst = S2_DIR / f"s2_{year}.tif"
        if dst.exists():
            print("есть", dst.name)
            continue
        print("год", year, [r["item_id"] for r in recs], flush=True)
        stack = {b: np.full((h, w), np.nan, "float32") for b in S2_BAND_ORDER}
        scl = np.zeros((h, w), "uint8")
        srcmap = np.zeros((h, w), "uint8")
        used = []
        for k, rec in enumerate(recs):
            item = client.get_collection(S2_COLLECTION).get_item(rec["item_id"])
            data = read_item(item)
            good = ~np.isin(data["SCL"], CLOUDY)
            has = data["SCL"] > 0
            if k == 0:
                fill = has
            else:
                fill = has & ((srcmap == 0) | (np.isin(scl, CLOUDY) & good))
            n = int(fill.sum())
            if n == 0:
                continue
            for b in S2_BAND_ORDER:
                stack[b][fill] = data[b][fill]
            scl[fill] = data["SCL"][fill]
            srcmap[fill] = k + 1
            used.append(dict(item_id=rec["item_id"], datetime=rec["datetime"], pixels=n,
                             processing_baseline=item.properties.get("s2:processing_baseline")))
            print("  ", rec["item_id"], "пикселей", n, flush=True)
            if not np.isin(scl[scl > 0], CLOUDY).any():
                break
        prof = dict(driver="GTiff", width=w, height=h, count=len(S2_BAND_ORDER) + 2, dtype="uint16",
                    crs=CRS, transform=transform, compress="deflate", predictor=2, tiled=True,
                    blockxsize=512, blockysize=512, nodata=0)
        with rasterio.open(dst, "w", **prof) as ds:
            for i, b in enumerate(S2_BAND_ORDER, 1):
                v = np.nan_to_num(np.clip(stack[b], 0.0001, 6.5) * 10000, nan=0).astype("uint16")
                ds.write(v, i)
                ds.set_band_description(i, b)
            ds.write(scl.astype("uint16"), len(S2_BAND_ORDER) + 1)
            ds.set_band_description(len(S2_BAND_ORDER) + 1, "SCL")
            ds.write(srcmap.astype("uint16"), len(S2_BAND_ORDER) + 2)
            ds.set_band_description(len(S2_BAND_ORDER) + 2, "SRC")
        meta = dict(year=int(year), scenes=used, crs=CRS, res=10,
                    bands=S2_BAND_ORDER + ["SCL", "SRC"],
                    cloud_left=float(np.isin(scl, CLOUDY).mean()))
        (S2_DIR / f"s2_{year}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        print("  сохранено", dst.name, "осталось облаков/нет данных", round(meta["cloud_left"], 4), flush=True)


if __name__ == "__main__":
    ys = [int(a) for a in sys.argv[1:]] or None
    main(ys)
