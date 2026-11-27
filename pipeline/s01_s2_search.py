"""Шаг 1. Поиск сцен Sentinel-2 L2A конца сезона абляции 2019–2026 и выбор лучшей сцены на год.

Облачность всего тайла недостаточна (см. план, шаг 2), поэтому для каждого кандидата
читается слой SCL (20 м) только внутри нашей рамки и считаются:
  * cloud  — доля облаков/теней облаков/cirrus в рамке;
  * snow_out — доля «снега» (SCL=11) вне контуров RGI 7 с буфером 300 м — индикатор сезонного снега;
  * nodata — доля пикселей без данных.
Балл = cloud*2 + snow_out + nodata*3; на год берётся минимальный, плюс 1–2 запасных.
Результат: work/s2/scenes_candidates.csv, work/s2/scenes_selected.json
"""
import json
import sys

import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from pystac_client import Client

from config import S2_STAC, S2_COLLECTION, S2_YEARS, S2_SEASON, S2_DIR
from grid import bbox_lonlat, warp_to_grid, grid, rgi_gdf, watershed_mask

import os
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "5")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")


def main():
    client = Client.open(S2_STAC)
    bbox = bbox_lonlat()
    transform20, w20, h20 = grid(20)
    rgi = rgi_gdf()
    rgi_buf = rasterize([(g, 1) for g in rgi.geometry.buffer(300)], out_shape=(h20, w20),
                        transform=transform20, dtype="uint8").astype(bool)
    ws = watershed_mask(20).astype(bool)

    rows = []
    for year in S2_YEARS:
        dt = f"{year}-{S2_SEASON[0]}/{year}-{S2_SEASON[1]}"
        items = list(client.search(collections=[S2_COLLECTION], bbox=bbox, datetime=dt,
                                   query={"eo:cloud_cover": {"lt": 60}}).items())
        print(year, "кандидатов:", len(items), flush=True)
        for it in items:
            if "scl" not in it.assets:
                continue
            try:
                with rasterio.open(it.assets["scl"].href) as src:
                    scl = warp_to_grid(src, resampling=Resampling.nearest, res=20, dtype="uint8")
            except Exception as e:  # noqa
                print("  ошибка", it.id, e, flush=True)
                continue
            valid = scl > 0
            cloud = np.isin(scl, [3, 8, 9, 10]) & ws
            snow_out = (scl == 11) & ws & ~rgi_buf
            r = dict(
                item_id=it.id, year=year, datetime=it.properties["datetime"],
                tile=it.properties.get("s2:mgrs_tile") or it.properties.get("grid:code"),
                scene_cloud=it.properties.get("eo:cloud_cover"),
                nodata=float(1 - (valid & ws).sum() / ws.sum()),
                cloud=float(cloud.sum() / max(1, (valid & ws).sum())),
                snow_out=float(snow_out.sum() / max(1, (valid & ws & ~rgi_buf).sum())),
                proc=it.properties.get("s2:processing_baseline"),
            )
            r["score"] = r["cloud"] * 2 + r["snow_out"] + r["nodata"] * 3
            rows.append(r)
            print("  ", it.id, {k: round(v, 3) for k, v in r.items() if isinstance(v, float)}, flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(S2_DIR / "scenes_candidates.csv", index=False)

    # дубликаты одного дня (разные тайлы/версии) — оставляем лучший
    df["date"] = df["datetime"].str[:10]
    df = df.sort_values("score").drop_duplicates("date")
    sel = {}
    for year, g in df.groupby("year"):
        g = g.sort_values("score")
        sel[int(year)] = g.head(3).to_dict("records")
    (S2_DIR / "scenes_selected.json").write_text(json.dumps(sel, indent=2, ensure_ascii=False), encoding="utf-8")
    for y, recs in sel.items():
        print(y, "лучшая:", recs[0]["item_id"], "score", round(recs[0]["score"], 3))


if __name__ == "__main__":
    main()
