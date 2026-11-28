"""Общие пути и параметры конвейера GlacierWatch Хоргос."""
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("GLACIERS_DATA", r"C:\glaciers_data"))  # можно переопределить переменной среды
RAW = DATA / "raw"
TEACHER = RAW / "teacher"
WORK = DATA / "work"
S2_DIR = WORK / "s2"
LS_DIR = WORK / "landsat"
DEM_DIR = WORK / "dem"
LABELS_DIR = WORK / "labels"
MODELS_DIR = DATA / "models"
PRED_DIR = WORK / "pred"
WEB_DATA = DATA / "web"          # то, что отдаёт бэкенд (тайлы, PNG, GeoJSON, SQLite)
DB_PATH = WEB_DATA / "glacierwatch.sqlite"

for p in [WORK, S2_DIR, LS_DIR, DEM_DIR, LABELS_DIR, MODELS_DIR, PRED_DIR, WEB_DATA]:
    p.mkdir(parents=True, exist_ok=True)

WATERSHED = TEACHER / "watershed.geojson"
RGI7 = RAW / "rgi" / "rgi7_khorgos.geojson"
GLIMS = RAW / "rgi" / "glims_khorgos.geojson"

CRS = "EPSG:32644"      # UTM 44N — метрическая проекция для площадей
RES = 10.0              # м, сетка Sentinel-2
BUFFER_M = 1500         # расширение рамки водосбора, чтобы не резать ледники на границе

S2_STAC = "https://earth-search.aws.element84.com/v1"
S2_COLLECTION = "sentinel-2-l2a"
S2_YEARS = list(range(2019, 2027))
S2_SEASON = ("07-20", "09-30")   # конец сезона абляции — минимум сезонного снега
S2_BANDS = {  # имя ассета earth-search -> короткое имя
    "blue": "B02", "green": "B03", "red": "B04", "nir": "B08",
    "rededge1": "B05", "swir16": "B11", "swir22": "B12",
}
S2_BAND_ORDER = ["B02", "B03", "B04", "B05", "B08", "B11", "B12"]

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
LS_YEARS = list(range(1989, 2027))
