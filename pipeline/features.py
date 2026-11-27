"""Признаки для моделей: каналы Sentinel-2, спектральные индексы и рельеф."""
import numpy as np
import rasterio

from config import S2_DIR, DEM_DIR, S2_BAND_ORDER

CLOUDY = [0, 3, 8, 9, 10]
OPT_NAMES = S2_BAND_ORDER + ["NDSI", "NDWI"]
DEM_NAMES = ["elev", "slope"]

# грубая нормализация (фиксированная, чтобы не подглядывать в тест)
ELEV_MEAN, ELEV_STD = 3000.0, 700.0
SLOPE_MEAN, SLOPE_STD = 25.0, 15.0


def nd(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        r = (a - b) / (a + b)
    return np.nan_to_num(r, nan=0.0, posinf=0.0, neginf=0.0).astype("float32")


def load_s2(year):
    with rasterio.open(S2_DIR / f"s2_{year}.tif") as ds:
        arr = ds.read().astype("float32")
        profile = ds.profile
    bands = {b: arr[i] / 10000.0 for i, b in enumerate(S2_BAND_ORDER)}
    scl = arr[len(S2_BAND_ORDER)].astype("uint8")
    src = arr[len(S2_BAND_ORDER) + 1].astype("uint8")
    return bands, scl, src, profile


def load_dem():
    with rasterio.open(DEM_DIR / "dem.tif") as ds:
        d = ds.read()
    return dict(elev=d[0], slope=d[1], aspect=d[2], hillshade=d[3])


def stack_features(bands, dem, use_dem=True):
    ndsi = nd(bands["B03"], bands["B11"])
    ndwi = nd(bands["B03"], bands["B08"])
    chans = [np.clip(bands[b], 0, 1.5) for b in S2_BAND_ORDER] + [ndsi, ndwi]
    if use_dem:
        chans += [(dem["elev"] - ELEV_MEAN) / ELEV_STD, (dem["slope"] - SLOPE_MEAN) / SLOPE_STD]
    x = np.stack(chans).astype("float32")
    return np.nan_to_num(x, nan=0.0)


def valid_mask(scl):
    return ~np.isin(scl, CLOUDY)
