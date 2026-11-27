"""Шаг 6. Эксперименты: порог NDSI, Random Forest, U-Net (оптика) и U-Net (оптика + рельеф).

U-Net: segmentation_models_pytorch, энкодер ResNet-34 с весами ImageNet; первый свёрточный слой
адаптируется под 9/11 входных каналов (smp повторяет/масштабирует веса RGB).
Обучение: train-блоки 2019–2024; выбор эпохи — по val-блокам 2019–2024.
Тесты (фиксированы до обучения):
  * spatial  — test-блоки, годы 2019–2024 (новые ледники, известные годы);
  * temporal — train+val блоки, годы 2025–2026 (известные ледники, будущие даты);
  * spatiotemporal — test-блоки, 2025–2026.
Метрики по пикселям с меткой (ignore исключён): IoU, Dice(F1), precision, recall; 95% ДИ — бутстреп по блокам.
Выход: models/<имя>.pt, docs/experiments.json
"""
import json
import sys
import time

import numpy as np
import rasterio
import torch
import torch.nn as nn
import segmentation_models_pytorch as smp
from sklearn.ensemble import RandomForestClassifier

from config import LABELS_DIR, MODELS_DIR, S2_YEARS, S2_DIR, PROJECT
from features import load_s2, load_dem, stack_features, nd
from s05_labels import BLOCK, TEMPORAL_TEST_YEARS

PATCH = 256
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
# AMP (fp16) выключен: на GTX 16xx cuDNN в fp16 даёт NaN уже на первом прямом проходе (проверено),
# а bf16 там эмулируется и в 4 раза медленнее fp32.
USE_AMP = False
rng = np.random.default_rng(0)
torch.manual_seed(0)


def load_all(use_dem):
    dem = load_dem()
    with rasterio.open(LABELS_DIR / "blocks.tif") as ds:
        blocks = ds.read(1)
    data = {}
    for y in S2_YEARS:
        if not (S2_DIR / f"s2_{y}.tif").exists():
            continue
        bands, scl, _, _ = load_s2(y)
        x = stack_features(bands, dem, use_dem=use_dem)
        with rasterio.open(LABELS_DIR / f"label_{y}.tif") as ds:
            lab = ds.read(1)
        data[y] = (x, lab)
    return data, blocks


def patch_origins(blocks, split):
    """Начала патчей, целиком лежащих в блоках нужного разбиения."""
    h, w = blocks.shape
    out = []
    for y0 in range(0, h - PATCH + 1, PATCH // 2):
        for x0 in range(0, w - PATCH + 1, PATCH // 2):
            b = blocks[y0:y0 + PATCH, x0:x0 + PATCH]
            if (b == split).all():
                out.append((y0, x0))
    return out


class DS(torch.utils.data.Dataset):
    def __init__(self, data, years, blocks, split, n_random, augment):
        self.items = []
        self.data = data
        h, w = blocks.shape
        self.augment = augment
        mask = blocks == split
        ys, xs = np.where(mask[: h - PATCH, : w - PATCH])
        for y in years:
            if y not in data:
                continue
            for _ in range(n_random):
                i = rng.integers(len(ys))
                y0, x0 = ys[i], xs[i]
                self.items.append((y, y0, x0))
        self.blocks = blocks
        self.split = split

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        y, y0, x0 = self.items[i]
        x, lab = self.data[y]
        xp = x[:, y0:y0 + PATCH, x0:x0 + PATCH].copy()
        lp = lab[y0:y0 + PATCH, x0:x0 + PATCH].copy()
        bp = self.blocks[y0:y0 + PATCH, x0:x0 + PATCH]
        lp[bp != self.split] = 255     # пиксели из чужих блоков не учитываются в потере
        if self.augment:
            k = np.random.randint(4)
            xp, lp = np.rot90(xp, k, (1, 2)), np.rot90(lp, k)
            if np.random.rand() < 0.5:
                xp, lp = xp[:, :, ::-1], lp[:, ::-1]
            # яркостная аугментация только оптических каналов (первые 7)
            xp = xp.copy()
            xp[:7] *= np.random.uniform(0.9, 1.1)
        return torch.from_numpy(np.ascontiguousarray(xp)), torch.from_numpy(np.ascontiguousarray(lp)).long()


def make_model(in_ch):
    return smp.Unet("resnet34", encoder_weights="imagenet", in_channels=in_ch, classes=1)


def loss_fn(logits, target):
    valid = target != 255
    if valid.sum() == 0:
        return logits.sum() * 0.0
    t = (target == 1).float()
    bce = nn.functional.binary_cross_entropy_with_logits(logits[:, 0][valid], t[valid])
    p = torch.sigmoid(logits[:, 0])[valid]
    dice = 1 - (2 * (p * t[valid]).sum() + 1) / (p.sum() + t[valid].sum() + 1)
    return bce + dice


@torch.no_grad()
def predict_full(model, x, batch=8):
    """Скользящее окно с перекрытием и усреднением."""
    model.eval()
    c, h, w = x.shape
    step = PATCH // 2
    prob = np.zeros((h, w), "float32")
    cnt = np.zeros((h, w), "float32")
    ys = list(range(0, max(1, h - PATCH) + 1, step)) + [h - PATCH]
    xs = list(range(0, max(1, w - PATCH) + 1, step)) + [w - PATCH]
    win = np.outer(np.hanning(PATCH) + 0.05, np.hanning(PATCH) + 0.05).astype("float32")
    coords = [(a, b) for a in sorted(set(ys)) for b in sorted(set(xs))]
    for i in range(0, len(coords), batch):
        cc = coords[i:i + batch]
        t = torch.from_numpy(np.stack([x[:, a:a + PATCH, b:b + PATCH] for a, b in cc])).to(DEVICE)
        with torch.autocast(DEVICE, enabled=USE_AMP):
            p = torch.sigmoid(model(t)[:, 0]).float().cpu().numpy()
        for (a, b), pp in zip(cc, p):
            prob[a:a + PATCH, b:b + PATCH] += pp * win
            cnt[a:a + PATCH, b:b + PATCH] += win
    return prob / np.maximum(cnt, 1e-6)


def confusion(pred, lab, region):
    m = region & (lab != 255)
    p, t = pred[m], lab[m] == 1
    return np.array([(p & t).sum(), (p & ~t).sum(), (~p & t).sum()], dtype="float64")


def scores(c):
    tp, fp, fn = c
    return dict(IoU=tp / max(1, tp + fp + fn), Dice=2 * tp / max(1, 2 * tp + fp + fn),
                precision=tp / max(1, tp + fp), recall=tp / max(1, tp + fn))


def evaluate(pred_by_year, data, blocks):
    """pred_by_year: {год: bool-маска}. Возвращает метрики по трём тестам + бутстреп по блокам."""
    h, w = blocks.shape
    nby, nbx = int(np.ceil(h / BLOCK)), int(np.ceil(w / BLOCK))
    settings = {
        "val": ([y for y in data if y not in TEMPORAL_TEST_YEARS], [1]),
        "spatial_test": ([y for y in data if y not in TEMPORAL_TEST_YEARS], [2]),
        "temporal_test": ([y for y in data if y in TEMPORAL_TEST_YEARS], [0, 1]),
        "spatiotemporal_test": ([y for y in data if y in TEMPORAL_TEST_YEARS], [2]),
    }
    res = {}
    for name, (years, splits) in settings.items():
        per_block = []
        for by in range(nby):
            for bx in range(nbx):
                sl = (slice(by * BLOCK, (by + 1) * BLOCK), slice(bx * BLOCK, (bx + 1) * BLOCK))
                bval = blocks[sl][0, 0]
                if bval not in splits:
                    continue
                c = np.zeros(3)
                for y in years:
                    lab = data[y][1][sl]
                    c += confusion(pred_by_year[y][sl], lab, np.ones_like(lab, bool))
                if c.sum() > 0:
                    per_block.append(c)
        if not per_block:
            continue
        per_block = np.array(per_block)
        tot = scores(per_block.sum(0))
        boots = []
        r = np.random.default_rng(1)
        for _ in range(500):
            idx = r.integers(len(per_block), size=len(per_block))
            boots.append(scores(per_block[idx].sum(0))["IoU"])
        tot["IoU_CI95"] = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
        tot["n_blocks"] = len(per_block)
        tot["years"] = years
        res[name] = {k: (float(v) if isinstance(v, (float, np.floating)) else v) for k, v in tot.items()}
    return res


def run_ndsi(data, blocks):
    """Базовый метод 1: порог NDSI, порог подбирается по train-блокам."""
    train_years = [y for y in data if y not in TEMPORAL_TEST_YEARS]
    best = None
    for thr in np.arange(0.2, 0.71, 0.05):
        c = np.zeros(3)
        for y in train_years:
            x, lab = data[y]
            c += confusion(x[7] > thr, lab, blocks == 0)
        iou = scores(c)["IoU"]
        if best is None or iou > best[1]:
            best = (float(thr), iou)
    thr = best[0]
    preds = {y: data[y][0][7] > thr for y in data}
    return preds, {"threshold": thr}


def run_rf(data, blocks, n=150000):
    """Базовый метод 2: Random Forest на тех же признаках по пикселям train-блоков."""
    train_years = [y for y in data if y not in TEMPORAL_TEST_YEARS]
    X, Y = [], []
    for y in train_years:
        x, lab = data[y]
        m = (blocks == 0) & (lab != 255)
        idx = np.flatnonzero(m)
        sel = rng.choice(idx, size=min(n // len(train_years), len(idx)), replace=False)
        X.append(x.reshape(x.shape[0], -1)[:, sel].T)
        Y.append(lab.reshape(-1)[sel])
    X, Y = np.concatenate(X), np.concatenate(Y)
    rf = RandomForestClassifier(n_estimators=60, max_depth=16, n_jobs=-1, random_state=0, class_weight="balanced")
    rf.fit(X, Y)
    preds = {}
    for y in data:
        x, lab = data[y]
        c, h, w = x.shape
        flat = x.reshape(c, -1)
        # прогноз только там, где он участвует в метриках (есть метка и блок разбиения)
        need = np.flatnonzero(((lab != 255) & (blocks != 255)).ravel())
        out = np.zeros(h * w, bool)
        for i in range(0, len(need), 1_000_000):
            idx = need[i:i + 1_000_000]
            out[idx] = rf.predict(flat[:, idx].T) == 1
        preds[y] = out.reshape(h, w)
    imp = dict(zip(range(X.shape[1]), rf.feature_importances_.round(4).tolist()))
    return preds, {"n_train_pixels": int(len(Y)), "feature_importance": imp}, rf


def run_unet(data, blocks, name, epochs=40):
    in_ch = next(iter(data.values()))[0].shape[0]
    train_years = [y for y in data if y not in TEMPORAL_TEST_YEARS]
    ds_tr = DS(data, train_years, blocks, 0, n_random=160, augment=True)
    ds_va = DS(data, train_years, blocks, 1, n_random=24, augment=False)
    dl_tr = torch.utils.data.DataLoader(ds_tr, batch_size=12, shuffle=True, num_workers=0)
    dl_va = torch.utils.data.DataLoader(ds_va, batch_size=12, shuffle=False, num_workers=0)
    model = make_model(in_ch).to(DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=epochs * len(dl_tr))
    scaler = torch.amp.GradScaler(enabled=USE_AMP)
    best, hist = (-1, 0), []
    for ep in range(epochs):
        model.train()
        t0, tl = time.time(), 0
        for xb, yb in dl_tr:
            xb, yb = xb.to(DEVICE), yb.to(DEVICE)
            opt.zero_grad()
            with torch.autocast(DEVICE, enabled=USE_AMP):
                out = model(xb)
            loss = loss_fn(out.float(), yb)
            if not torch.isfinite(loss):
                raise RuntimeError("нечисловая потеря — обучение остановлено")
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
            tl += loss.item()
        model.eval()
        c = np.zeros(3)
        vl = 0
        with torch.no_grad():
            for xb, yb in dl_va:
                xb, yb = xb.to(DEVICE), yb.to(DEVICE)
                with torch.autocast(DEVICE, enabled=USE_AMP):
                    out = model(xb)
                vl += loss_fn(out.float(), yb).item()
                p = (torch.sigmoid(out[:, 0]) > 0.5).cpu().numpy()
                c += confusion(p, yb.cpu().numpy(), np.ones_like(p, bool))
        viou = scores(c)["IoU"]
        hist.append(dict(epoch=ep, train_loss=tl / len(dl_tr), val_loss=vl / len(dl_va), val_IoU=viou,
                         sec=time.time() - t0))
        print(name, hist[-1], flush=True)
        if viou > best[0]:
            best = (viou, ep)
            torch.save(model.state_dict(), MODELS_DIR / f"{name}.pt")
    model.load_state_dict(torch.load(MODELS_DIR / f"{name}.pt", map_location=DEVICE))
    probs = {y: predict_full(model, data[y][0]) for y in data}
    # порог вероятности — по валидации
    best_thr = (0.5, -1)
    for thr in [0.3, 0.4, 0.5, 0.6, 0.7]:
        c = np.zeros(3)
        for y in train_years:
            c += confusion(probs[y] > thr, data[y][1], blocks == 1)
        s = scores(c)["IoU"]
        if s > best_thr[1]:
            best_thr = (thr, s)
    preds = {y: probs[y] > best_thr[0] for y in probs}
    info = dict(in_channels=in_ch, epochs=epochs, best_epoch=best[1], best_val_IoU=best[0],
                threshold=best_thr[0], history=hist, n_train_patches=len(ds_tr),
                encoder="resnet34/imagenet")
    return preds, info, probs


def main():
    which = sys.argv[1:] or ["ndsi", "rf", "unet_opt", "unet_dem"]
    out_path = PROJECT / "docs" / "experiments.json"
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    data_opt = data_dem = None
    for exp in which:
        t0 = time.time()
        if exp in ("ndsi", "rf", "unet_dem"):
            if data_dem is None:
                data_dem, blocks = load_all(use_dem=True)
            data = data_dem
        else:
            if data_opt is None:
                data_opt, blocks = load_all(use_dem=False)
            data = data_opt
        if exp == "ndsi":
            preds, info = run_ndsi(data, blocks)
        elif exp == "rf":
            preds, info, _ = run_rf(data, blocks)
        else:
            preds, info, probs = run_unet(data, blocks, exp)
            if exp == "unet_dem":
                np.savez_compressed(MODELS_DIR / "unet_dem_probs.npz", **{str(y): (p * 255).astype("uint8") for y, p in probs.items()})
        info["metrics"] = evaluate(preds, data, blocks)
        info["seconds"] = time.time() - t0
        results[exp] = info
        print(exp, json.dumps(info["metrics"], indent=1), flush=True)
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
