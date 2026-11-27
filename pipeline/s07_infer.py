"""Шаг 7. Применение лучшей модели ко всем годам Sentinel-2, векторизация и площади по ледникам.

* вероятность ледника (U-Net оптика+рельеф) -> маска по порогу из валидации;
* маска ограничивается зоной RGI 7 с буфером 500 м (модель не используется для поиска новых ледников
  далеко от каталога — там высок риск спутать с многолетним снегом);
* пиксели под облаками -> «нет данных», а не «нет льда»;
* площадь считается в EPSG:32644 (10×10 м = 100 м²) для каждого ледника RGI (пиксели внутри
  буфера относятся к ближайшему контуру), а также суммарно по водосбору;
* чувствительность: площадь при дилатации/эрозии маски на 1 пиксель (±10 м по границе).
  Это анализ чувствительности, не 95% доверительный интервал.

Выход: work/pred/glacier_<год>.tif (0/1, 255 нет данных), prob_<год>.tif (uint8),
       work/pred/glaciers_<год>.geojson, work/pred/glacier_areas.csv
"""
import json

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import torch
from rasterio.features import rasterize, shapes
from scipy import ndimage as ndi
from shapely.geometry import shape

from config import MODELS_DIR, PRED_DIR, S2_YEARS, S2_DIR, CRS, PROJECT
from features import load_s2, load_dem, stack_features, valid_mask
from grid import grid, rgi_gdf, watershed_mask
import s06_train as T

MODEL = "unet_dem"


def nearest_labels(rgi, transform, h, w, buf=500):
    """Растр индексов ледника RGI: каждый пиксель зоны (буфер 500 м) -> ближайший контур."""
    idx = rasterize([(g, i + 1) for i, g in enumerate(rgi.geometry)], (h, w), transform=transform, dtype="int32")
    zone = rasterize([(g.buffer(buf), 1) for g in rgi.geometry], (h, w), transform=transform).astype(bool)
    dist, (iy, ix) = ndi.distance_transform_edt(idx == 0, return_indices=True)
    near = idx[iy, ix]
    near[~zone] = 0
    return near, zone


def main():
    exps = json.loads((PROJECT / "docs" / "experiments.json").read_text(encoding="utf-8"))
    thr = exps[MODEL]["threshold"]
    in_ch = exps[MODEL]["in_channels"]
    model = T.make_model(in_ch).to(T.DEVICE)
    model.load_state_dict(torch.load(MODELS_DIR / f"{MODEL}.pt", map_location=T.DEVICE))
    dem = load_dem()
    transform, w, h = grid()
    rgi = rgi_gdf().reset_index(drop=True)
    near, zone = nearest_labels(rgi, transform, h, w)
    ws = watershed_mask().astype(bool)
    rgi["in_ws"] = [bool(ws[(near == i + 1)].any()) for i in range(len(rgi))]
    rows = []
    prof = dict(driver="GTiff", width=w, height=h, count=1, dtype="uint8", crs=CRS, transform=transform,
                compress="deflate", tiled=True, blockxsize=512, blockysize=512)
    for year in S2_YEARS:
        if not (S2_DIR / f"s2_{year}.tif").exists():
            continue
        bands, scl, _, _ = load_s2(year)
        x = stack_features(bands, dem, use_dem=True)
        prob = T.predict_full(model, x)
        valid = valid_mask(scl)
        mask = (prob > thr) & zone
        mask = ndi.binary_opening(mask, iterations=1)
        mask = ndi.binary_fill_holes(mask) & zone
        # убрать мелкие обрывки < 0.01 км² (100 пикс.)
        lab, n = ndi.label(mask)
        sizes = ndi.sum(mask, lab, range(1, n + 1))
        mask = np.isin(lab, np.flatnonzero(sizes >= 100) + 1)
        out = np.where(valid, mask.astype("uint8"), 255).astype("uint8")
        with rasterio.open(PRED_DIR / f"glacier_{year}.tif", "w", **prof) as ds:
            ds.write(out, 1)
        with rasterio.open(PRED_DIR / f"prob_{year}.tif", "w", **{**prof, "nodata": None}) as ds:
            ds.write((prob * 255).astype("uint8"), 1)
        dil = ndi.binary_dilation(mask) & zone
        ero = ndi.binary_erosion(mask)
        cloud_in_zone = (~valid) & zone
        counts = np.bincount(near[mask].ravel(), minlength=len(rgi) + 1)
        c_dil = np.bincount(near[dil].ravel(), minlength=len(rgi) + 1)
        c_ero = np.bincount(near[ero].ravel(), minlength=len(rgi) + 1)
        c_cloud = np.bincount(near[cloud_in_zone].ravel(), minlength=len(rgi) + 1)
        c_zone = np.bincount(near[zone].ravel(), minlength=len(rgi) + 1)
        for i, r in rgi.iterrows():
            k = i + 1
            rows.append(dict(rgi_id=r["rgi_id"], year=year, source="S2-UNet",
                             area_km2=counts[k] * 1e-4, area_min_km2=c_ero[k] * 1e-4, area_max_km2=c_dil[k] * 1e-4,
                             nodata_frac=float(c_cloud[k] / max(1, c_zone[k]))))
        # векторизация
        geoms = [shape(g) for g, v in shapes(mask.astype("uint8"), mask=mask, transform=transform) if v == 1]
        gdf = gpd.GeoDataFrame({"year": [year] * len(geoms)}, geometry=geoms, crs=CRS)
        gdf["geometry"] = gdf.geometry.simplify(5)
        gdf["area_km2"] = gdf.geometry.area / 1e6
        gdf.to_crs("EPSG:4326").to_file(PRED_DIR / f"glaciers_{year}.geojson", driver="GeoJSON")
        tot = counts[1:].sum() * 1e-4
        print(year, "площадь ледников в зоне RGI, км²:", round(tot, 2), flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(PRED_DIR / "glacier_areas.csv", index=False)
    rgi[["rgi_id", "in_ws"]].to_csv(PRED_DIR / "rgi_in_ws.csv", index=False)


if __name__ == "__main__":
    main()
