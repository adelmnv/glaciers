"""Шаг 9. Длинный ряд площади ледников по Landsat (1989–2026): классический метод NDSI.

NDSI = (G − SWIR1)/(G + SWIR1) > 0.40 (стандартный порог; порог, лучше всего совпадающий с U-Net
на годах 2019–2026, сохраняется только как диагностика расхождения методов);
только в зоне RGI 7 + 500 м; облако/нет данных -> исключается.
Год помечается как надёжный, если доля облаков/нет данных в зоне < 5% и сезонный снег вне
ледников < 10%. Обломочный лёд NDSI не видит — ряд Landsat систематически ниже U-Net.

Выход: work/pred/landsat_areas.csv (по ледникам и итог), work/pred/landsat_total.csv
"""
import json

import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize
from scipy import ndimage as ndi

from config import LS_DIR, PRED_DIR, LS_YEARS
from grid import grid, rgi_gdf

RES = 30


def main():
    transform, w, h = grid(RES)
    rgi = rgi_gdf().reset_index(drop=True)
    idx = rasterize([(g, i + 1) for i, g in enumerate(rgi.geometry)], (h, w), transform=transform, dtype="int32")
    zone = rasterize([(g.buffer(500), 1) for g in rgi.geometry], (h, w), transform=transform).astype(bool)
    _, (iy, ix) = ndi.distance_transform_edt(idx == 0, return_indices=True)
    near = idx[iy, ix]
    near[~zone] = 0
    ys = {}
    for y in LS_YEARS:
        p = LS_DIR / f"ls_{y}.tif"
        if not p.exists():
            continue
        with rasterio.open(p) as ds:
            a = ds.read().astype("float32")
        g, s1 = a[1] / 1e4, a[4] / 1e4
        with np.errstate(divide="ignore", invalid="ignore"):
            ndsi = np.nan_to_num((g - s1) / (g + s1))
        flag = a[6]
        meta = json.loads((LS_DIR / f"ls_{y}.json").read_text(encoding="utf-8"))
        ys[y] = (ndsi, flag, meta)
    # калибровка порога по S2-U-Net (годы пересечения)
    s2 = pd.read_csv(PRED_DIR / "glacier_areas.csv") if (PRED_DIR / "glacier_areas.csv").exists() else None
    thr = 0.40
    calib = None
    if s2 is not None:
        s2tot = s2.groupby("year").area_km2.sum()
        common = [y for y in ys if y in s2tot.index]
        best = None
        for t in np.arange(0.25, 0.66, 0.025):
            err = []
            for y in common:
                ndsi, flag, _ = ys[y]
                ok = zone & (flag == 1) | (zone & (flag == 3))
                if (~ok & zone).mean() > 0.05:
                    continue
                err.append(((ndsi > t) & zone & (flag > 0) & (flag != 2)).sum() * 9e-4 - s2tot[y])
            if err:
                e = float(np.mean(np.abs(err)))
                if best is None or e < best[1]:
                    best = (float(t), e)
        if best:
            # используем стандартный порог 0.40 (не подгоняем под модель, чтобы ряды оставались независимыми);
            # оптимальный порог сохраняется только как диагностика расхождения сенсоров/методов
            calib = dict(best_threshold_vs_s2=best[0], mean_abs_err_km2_at_best=best[1], years=common)
    rows, tot = [], []
    for y, (ndsi, flag, meta) in sorted(ys.items()):
        valid = (flag > 0) & (flag != 2)
        ice = (ndsi > thr) & zone & valid
        ice = ndi.binary_opening(ice)
        cnt = np.bincount(near[ice].ravel(), minlength=len(rgi) + 1)
        cz = np.bincount(near[zone].ravel(), minlength=len(rgi) + 1)
        cc = np.bincount(near[zone & ~valid].ravel(), minlength=len(rgi) + 1)
        for i, r in rgi.iterrows():
            rows.append(dict(rgi_id=r["rgi_id"], year=y, source="Landsat-NDSI", area_km2=cnt[i + 1] * 9e-4,
                             nodata_frac=float(cc[i + 1] / max(1, cz[i + 1]))))
        nodata = float((zone & ~valid).sum() / zone.sum())
        tot.append(dict(year=y, area_km2=float(cnt[1:].sum() * 9e-4), nodata_frac=nodata,
                        snow_out=meta.get("snow_out"), platform=meta.get("platform"), item_id=meta.get("item_id"),
                        date=meta.get("datetime", "")[:10],
                        reliable=bool(nodata < 0.05 and (meta.get("snow_out") or 0) < 0.10)))
        print(y, meta.get("platform"), round(tot[-1]["area_km2"], 2), "надёжно" if tot[-1]["reliable"] else "", flush=True)
    pd.DataFrame(rows).to_csv(PRED_DIR / "landsat_areas.csv", index=False)
    pd.DataFrame(tot).to_csv(PRED_DIR / "landsat_total.csv", index=False)
    (PRED_DIR / "landsat_calibration.json").write_text(json.dumps(dict(threshold=thr, calibration=calib), indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
