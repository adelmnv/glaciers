"""Шаг 5. Слабые метки ледников и пространственное разбиение на train/val/test.

Разметки специалистов нет, поэтому метки строятся из двух независимых источников знания
и там, где они противоречат, ставится ignore (255) — модель не заставляют угадывать:

  ЛЕДНИК (1):  внутри контура RGI 7 (эрозия 20 м) И (NDSI > 0.40 ИЛИ «вероятный обломочный лёд»:
               уклон < 20°, высота > 3200 м, NDWI < 0.2 и внутри RGI с эрозией 60 м)
  ФОН (0):     вне RGI с буфером 60 м И NOT(NDSI > 0.40 и высота > 3300 м)
               (низкий снег вне RGI в конце лета — сезонный, это фон)
  IGNORE (255): облака/нет данных; полоса ±60/20 м у границы RGI; лёд/снег вне RGI высоко в горах
               (может быть не учтённый в RGI ледник или многолетний снежник);
               внутри RGI без признаков льда (могло растаять после 2002 г. или скрытый обломками лёд).

Контуры RGI 7 датированы 2002 г., поэтому это «слабая» разметка. Независимость теста
обеспечивается разделением по пространственным блокам 5.12 км (не по пикселям и не по случайным
перекрывающимся тайлам) и отдельным временным тестом (2025–2026).

Выход: work/labels/label_<год>.tif, work/labels/blocks.tif (0 train,1 val,2 test, 255 вне), split.json
"""
import json

import numpy as np
import rasterio
from rasterio.features import rasterize
from scipy import ndimage as ndi

from config import LABELS_DIR, S2_YEARS, S2_DIR, CRS
from grid import grid, rgi_gdf, watershed_mask
from features import load_s2, load_dem, nd, valid_mask

BLOCK = 512  # пикселей = 5.12 км
TEMPORAL_TEST_YEARS = [2025, 2026]


def make_blocks(h, w, rgi_m, seed=42):
    nby, nbx = int(np.ceil(h / BLOCK)), int(np.ceil(w / BLOCK))
    glac = np.zeros((nby, nbx))
    for by in range(nby):
        for bx in range(nbx):
            glac[by, bx] = rgi_m[by * BLOCK:(by + 1) * BLOCK, bx * BLOCK:(bx + 1) * BLOCK].sum()
    rng = np.random.default_rng(seed)
    ids = [(by, bx) for by in range(nby) for bx in range(nbx) if glac[by, bx] > 2000]
    rng.shuffle(ids)
    # распределяем блоки так, чтобы доля ледниковых пикселей была ~ 65/15/20
    total = sum(glac[i] for i in ids)
    split = {}
    acc = {0: 0, 1: 0, 2: 0}
    target = {0: 0.65, 1: 0.15, 2: 0.20}
    for i in sorted(ids, key=lambda i: -glac[i]):
        k = min(target, key=lambda s: acc[s] / total - target[s])
        split[i] = k
        acc[k] += glac[i]
    blocks = np.full((h, w), 255, "uint8")
    for (by, bx), k in split.items():
        blocks[by * BLOCK:(by + 1) * BLOCK, bx * BLOCK:(bx + 1) * BLOCK] = k
    # блоки без ледников -> train (фоновые примеры), но только половина, чтобы не раздувать
    for by in range(nby):
        for bx in range(nbx):
            if (by, bx) not in split:
                blocks[by * BLOCK:(by + 1) * BLOCK, bx * BLOCK:(bx + 1) * BLOCK] = 0 if (by + bx) % 2 == 0 else 255
    frac = {k: acc[k] / total for k in acc}
    return blocks, split, frac


def main():
    transform, w, h = grid()
    rgi = rgi_gdf()
    shapes = list(rgi.geometry)
    r_er20 = rasterize([(g.buffer(-20), 1) for g in shapes if not g.buffer(-20).is_empty], (h, w), transform=transform).astype(bool)
    r_er60 = rasterize([(g.buffer(-60), 1) for g in shapes if not g.buffer(-60).is_empty], (h, w), transform=transform).astype(bool)
    r_buf60 = rasterize([(g.buffer(60), 1) for g in shapes], (h, w), transform=transform).astype(bool)
    rgi_m = rasterize([(g, 1) for g in shapes], (h, w), transform=transform).astype(bool)
    dem = load_dem()
    elev, slope = dem["elev"], dem["slope"]

    blocks, split, frac = make_blocks(h, w, rgi_m)
    prof = dict(driver="GTiff", width=w, height=h, count=1, dtype="uint8", crs=CRS, transform=transform,
                compress="deflate", tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open(LABELS_DIR / "blocks.tif", "w", **prof) as ds:
        ds.write(blocks, 1)
    stats = {}
    for year in S2_YEARS:
        p = S2_DIR / f"s2_{year}.tif"
        if not p.exists():
            continue
        bands, scl, src, _ = load_s2(year)
        ndsi = nd(bands["B03"], bands["B11"])
        ndwi = nd(bands["B03"], bands["B08"])
        valid = valid_mask(scl)
        ice = ndsi > 0.40
        debris = r_er60 & (slope < 20) & (elev > 3200) & (ndwi < 0.2) & ~ice
        lab = np.full((h, w), 255, "uint8")
        glacier = r_er20 & (ice | debris)
        bg = ~r_buf60 & ~(ice & (elev > 3300))
        lab[bg] = 0
        lab[glacier] = 1
        lab[~valid] = 255
        # мелкий шум ледника вне контуров не нужен — метки уже ограничены RGI
        with rasterio.open(LABELS_DIR / f"label_{year}.tif", "w", **prof) as ds:
            ds.write(lab, 1)
        stats[year] = {"glacier_px": int((lab == 1).sum()), "bg_px": int((lab == 0).sum()),
                       "ignore_px": int((lab == 255).sum()),
                       "rgi_px": int(rgi_m.sum()),
                       "glacier_share_of_rgi": float((lab == 1).sum() / rgi_m.sum())}
        print(year, stats[year], flush=True)
    meta = dict(block_px=BLOCK, split_fraction_glacier_px=frac, temporal_test_years=TEMPORAL_TEST_YEARS,
                n_blocks={k: sum(1 for v in split.values() if v == k) for k in (0, 1, 2)}, label_stats=stats,
                rule="см. docstring s05_labels.py")
    (LABELS_DIR / "split.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(meta["n_blocks"], frac)


if __name__ == "__main__":
    main()
