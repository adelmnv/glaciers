"""Шаг 8. Высокогорные озёра (дополнительный слой): NDWI по Sentinel-2 и динамика площади.

Правило: NDWI(G,NIR) > 0.25 И MNDWI(G,SWIR1) > 0.1, высота > 2800 м, уклон < 15° (подавление теней),
не облако (SCL), площадь ≥ 0.0025 км² (25 пикселей 10 м). Отдельные контуры по годам
связываются в «объект озера» по пересечению с объединённым контуром всех лет.
Новое озеро (нет площади в первом году) получает статус «новое», а не бесконечный % роста.

Выход: work/pred/lakes_<год>.geojson, work/pred/lakes.geojson (объекты), work/pred/lake_areas.csv
"""
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import shapes
from scipy import ndimage as ndi
from shapely.geometry import shape

from config import PRED_DIR, S2_YEARS, S2_DIR, CRS
from features import load_s2, load_dem, nd, valid_mask
from grid import grid

MIN_PX = 25


def main():
    dem = load_dem()
    transform, w, h = grid()
    per_year = {}
    for year in S2_YEARS:
        if not (S2_DIR / f"s2_{year}.tif").exists():
            continue
        b, scl, _, _ = load_s2(year)
        ndwi = nd(b["B03"], b["B08"])
        mndwi = nd(b["B03"], b["B11"])
        water = (ndwi > 0.25) & (mndwi > 0.1) & (dem["elev"] > 2800) & (dem["slope"] < 15) & (scl == 6)
        water = ndi.binary_opening(water)
        lab, n = ndi.label(water)
        sizes = ndi.sum(water, lab, range(1, n + 1))
        water = np.isin(lab, np.flatnonzero(sizes >= MIN_PX) + 1)
        geoms = [shape(g) for g, v in shapes(water.astype("uint8"), mask=water, transform=transform) if v == 1]
        gdf = gpd.GeoDataFrame({"year": [year] * len(geoms)}, geometry=geoms, crs=CRS)
        gdf["area_km2"] = gdf.geometry.area / 1e6
        valid = valid_mask(scl)
        per_year[year] = (gdf, valid)
        print(year, "озёр:", len(gdf), "площадь км²:", round(gdf.area_km2.sum(), 3), flush=True)
    allg = pd.concat([g for g, _ in per_year.values()])
    union = gpd.GeoDataFrame(geometry=list(allg.buffer(20).union_all().geoms if hasattr(allg.buffer(20).union_all(), "geoms") else [allg.buffer(20).union_all()]), crs=CRS)
    union["lake_id"] = [f"L{i + 1:03d}" for i in range(len(union))]
    rows = []
    years = sorted(per_year)
    for year, (gdf, valid) in per_year.items():
        j = gpd.sjoin(gdf, union, predicate="intersects", how="left")
        gdf["lake_id"] = j.groupby(level=0)["lake_id"].first()
        gdf.to_crs("EPSG:4326").to_file(PRED_DIR / f"lakes_{year}.geojson", driver="GeoJSON")
        areas = gdf.groupby("lake_id")["area_km2"].sum()
        for _, u in union.iterrows():
            # есть ли данные над объектом в этом году (облачность)
            minx, miny, maxx, maxy = u.geometry.bounds
            c0, r0 = ~transform * (minx, maxy)
            c1, r1 = ~transform * (maxx, miny)
            sub = valid[max(0, int(r0)):int(r1) + 1, max(0, int(c0)):int(c1) + 1]
            ok = sub.mean() > 0.9 if sub.size else False
            rows.append(dict(lake_id=u.lake_id, year=year,
                             area_km2=float(areas.get(u.lake_id, 0.0)) if ok else None, observed=bool(ok)))
    df = pd.DataFrame(rows)
    df.to_csv(PRED_DIR / "lake_areas.csv", index=False)
    # характеристики объектов
    stats = []
    for _, u in union.iterrows():
        s = df[(df.lake_id == u.lake_id) & df.observed].sort_values("year")
        first = s.iloc[0] if len(s) else None
        last = s.iloc[-1] if len(s) else None
        a1, a2 = (first.area_km2 if first is not None else None), (last.area_km2 if last is not None else None)
        n_seen = int((s.area_km2 > 0).sum())
        status = "нет данных"
        dA = dP = None
        if a1 is not None and a2 is not None:
            dA = a2 - a1
            if a1 == 0 and a2 == 0:
                dA = None
                status = "только в отдельные годы"
            elif a1 == 0 and a2 > 0:
                status = "новое"
            elif a1 > 0 and a2 == 0:
                status = "не обнаружено в последний год"
            else:
                dP = 100 * dA / a1
                status = "рост" if dP > 10 else ("сокращение" if dP < -10 else "без значимых изменений")
        c = u.geometry.centroid
        stats.append(dict(lake_id=u.lake_id, first_year=int(first.year) if first is not None else None,
                          last_year=int(last.year) if last is not None else None,
                          area_first=a1, area_last=a2, dA_km2=dA, dA_pct=dP, years_detected=n_seen,
                          status=status, elev_m=float(dem["elev"][int((~transform * (c.x, c.y))[1]), int((~transform * (c.x, c.y))[0])]),
                          geometry=u.geometry.buffer(-20)))
    obj = gpd.GeoDataFrame(stats, geometry="geometry", crs=CRS)
    # отсеиваем «озёра», найденные лишь в одном году (часто тени/лужи талой воды)
    obj["reliable"] = obj.years_detected >= 2
    obj.to_crs("EPSG:4326").to_file(PRED_DIR / "lakes.geojson", driver="GeoJSON")
    print("объектов озёр:", len(obj), "надёжных (≥2 лет):", int(obj.reliable.sum()))


if __name__ == "__main__":
    main()
