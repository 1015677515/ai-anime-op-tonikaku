# -*- coding: utf-8 -*-
"""对比三个版本的清晰度：A（1344→VSR）/ B（1088p 原生）/ C（1088p→VSR）。

方法：
  1. 各版本抽同一帧（第 12 帧）
  2. 计算客观指标：
     - 边缘锐度（Laplacian 方差，越高越锐）
     - 局部对比度（Tenengrad 能量）
     - 高频能量占比（FFT 高频分量）
  3. 生成同帧对比图 + 局部放大（200%）对比图

用法:
  python compare_versions.py --seg S10
  python compare_versions.py --seg S10 --seg S12
"""
import argparse
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
OUT = os.path.join(ROOT, "_analysis", "_验收联系表")
TMP = os.path.join(ROOT, "_analysis", "_tmp", "_cmp")

VARIANTS = [
    ("A_1344转VSR", os.path.join(ROOT, "超分待验收", "{seg}", "{seg}_超分_8步源_1920x1088.mp4")),
    ("B_1088p原生", os.path.join(ROOT, "一采待验收", "{seg}", "{seg}_1088p_20step_一采.mp4")),
    ("C_1088p转VSR", os.path.join(ROOT, "超分待验收", "{seg}", "{seg}_1088p_VSR_20步源_1920x1088.mp4")),
]

FRAME = 12


def extract(src, idx, dst):
    if not os.path.exists(src):
        return False
    subprocess.run([FF, "-y", "-v", "error", "-i", src,
                    "-vf", "select='eq(n,%d)'" % idx, "-frames:v", "1", dst],
                   check=True)
    return os.path.exists(dst)


def metrics(path):
    """返回 (laplacian 方差, Tenengrad, 高频占比)"""
    a = np.asarray(Image.open(path).convert("L"), dtype=np.float32)
    # Laplacian（用简单卷积核）
    k = np.array([[0, 1, 0], [1, -4, 1], [0, 1, 0]], dtype=np.float32)
    h, w = a.shape
    lap = np.zeros((h - 2, w - 2), dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            if k[dy, dx]:
                lap += k[dy, dx] * a[dy:dy + h - 2, dx:dx + w - 2]
    lap_var = float(lap.var())

    # Tenengrad（Sobel 梯度能量）
    gx = np.zeros((h - 1, w), dtype=np.float32)
    gy = np.zeros((h, w - 1), dtype=np.float32)
    gx[:, :] = a[1:, :] - a[:-1, :]
    gy[:, :] = a[:, 1:] - a[:, :-1]
    tenengrad = float((gx[:h-1, :w-1] ** 2 + gy[:h-1, :w-1] ** 2).mean())

    # FFT 高频占比
    f = np.fft.fftshift(np.abs(np.fft.fft2(a)))
    cy, cx = h // 2, w // 2
    r = min(h, w) // 8
    yy, xx = np.ogrid[:h, :w]
    high = ((yy - cy) ** 2 + (xx - cx) ** 2) > r * r
    hf = float(f[high].sum() / (f.sum() + 1e-9))

    return lap_var, tenengrad, hf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", required=True)
    ap.add_argument("--frame", type=int, default=FRAME)
    a = ap.parse_args()

    os.makedirs(TMP, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)

    for seg in a.seg:
        print("=" * 84)
        print("%s  第 %d 帧对比" % (seg, a.frame))
        print("-" * 84)
        print("%-16s %12s %12s %10s %8s" % ("版本", "Laplacian", "Tenengrad", "高频%", "文件"))
        print("-" * 84)

        imgs = []
        rows = []
        for label, pat in VARIANTS:
            src = pat.format(seg=seg)
            dst = os.path.join(TMP, "%s_%s.png" % (seg, label.split("_")[0]))
            if not extract(src, a.frame, dst):
                print("%-16s 缺失" % label)
                continue
            lv, tg, hf = metrics(dst)
            size = os.path.getsize(src) / 1048576
            print("%-16s %12.1f %12.2f %9.3f%% %7.2fMB"
                  % (label, lv, tg, hf * 100, size))
            imgs.append((label, dst))
            rows.append((label, lv, tg, hf))

        if len(imgs) < 2:
            print("  跳过拼图（不足两个版本）")
            continue

        # 拼三版本全图
        W, H = 640, 363
        canvas = Image.new("RGB", (W * len(imgs), H + 24), (16, 16, 16))
        d = ImageDraw.Draw(canvas)
        for i, (label, p) in enumerate(imgs):
            im = Image.open(p).convert("RGB").resize((W, H), Image.LANCZOS)
            canvas.paste(im, (i * W, 24))
            d.text((i * W + 5, 5), label, fill=(255, 255, 0))
        out1 = os.path.join(OUT, "%s_三版本对比.jpg" % seg)
        canvas.save(out1, quality=94)

        # 局部放大 2 倍（取脸部区域：中央偏左）
        CW, CH = 400, 400
        canvas2 = Image.new("RGB", (CW * len(imgs), CH + 24), (16, 16, 16))
        d2 = ImageDraw.Draw(canvas2)
        for i, (label, p) in enumerate(imgs):
            im = Image.open(p).convert("RGB")
            w, h = im.size
            box = (int(w * 0.30), int(h * 0.15), int(w * 0.30) + 240, int(h * 0.15) + 240)
            crop = im.crop(box).resize((CW, CH), Image.NEAREST)   # NEAREST 看像素
            canvas2.paste(crop, (i * CW, 24))
            d2.text((i * CW + 5, 5), label + " (200%)", fill=(255, 255, 0))
        out2 = os.path.join(OUT, "%s_局部放大200pct.jpg" % seg)
        canvas2.save(out2, quality=95)

        print()
        print("  → %s" % out1)
        print("  → %s" % out2)

    return 0


if __name__ == "__main__":
    sys.exit(main())