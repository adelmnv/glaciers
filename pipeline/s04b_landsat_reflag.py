"""Пересчёт канала качества (QA) уже загруженных сцен Landsat по уточнённому правилу qa_flags()
без повторной загрузки спектральных каналов. Обновляет nodata/cloud/snow_out в ls_<год>.json."""
import json
import os

import numpy as np
import planetary_computer as pc
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from pystac_client import Client

from config import PC_STAC, LS_DIR
from grid import grid, warp_to_grid, rgi_gdf, watershed_mask
from s04_landsat import qa_flags, RES

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")


def main():
    col = Client.open(PC_STAC, modifier=pc.sign_inplace).get_collection("landsat-c2-l2")
    transform, w, h = grid(RES)
    rgi = rgi_gdf()
    rgi_buf = rasterize([(g, 1) for g in rgi.geometry.buffer(300)], out_shape=(h, w), transform=transform).astype(bool)
    ws = watershed_mask(RES).astype(bool)
    for jp in sorted(LS_DIR.glob("ls_*.json")):
        meta = json.loads(jp.read_text(encoding="utf-8"))
        it = col.get_item(meta["item_id"])
        with rasterio.open(it.assets["qa_pixel"].href) as src:
            qa = warp_to_grid(src, resampling=Resampling.nearest, res=RES, dtype="uint16", nodata=1)
        fill, cloud, snow = qa_flags(qa)
        flag = np.where(fill, 0, np.where(cloud, 2, np.where(snow, 3, 1))).astype("uint16")
        tif = LS_DIR / jp.name.replace(".json", ".tif")
        with rasterio.open(tif, "r+") as ds:
            ds.write(flag, 7)
        valid = ~fill & ws
        meta.update(nodata=float(1 - valid.sum() / ws.sum()),
                    cloud=float((cloud & valid).sum() / max(1, valid.sum())),
                    snow_out=float((snow & valid & ~rgi_buf).sum() / max(1, (valid & ~rgi_buf).sum())),
                    qa_rule="cloud_hi|cirrus_hi")
        jp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        print(jp.stem, it.properties.get("platform"), "облака", round(meta["cloud"], 3), "снег вне", round(meta["snow_out"], 3),
              "нет данных", round(meta["nodata"], 3), flush=True)


if __name__ == "__main__":
    main()
