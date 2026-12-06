# -*- coding: utf-8 -*-
"""为待验收的每段生成联系表（contact sheet）：均匀抽 7 帧拼成 1×7。

用途：逐段快速浏览，判断换人效果是否到位。

输出：_analysis/_验收联系表/<段>_联系表.jpg

用法:
  python make_contact_sheets.py
  python make_contact_sheets.py --seg S14red --seg S7
"""
import argparse
import json
import os
import subprocess
import sys

from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
VSR = os.path.join(ROOT, "超分待验收")
OUT = os.path.join(ROOT, "_analysis", "_验收联系表")
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
FP = r"<FFMPEG_DIR>/ffprobe.exe"
TMP = os.path.join(ROOT, "_analysis", "_tmp", "_cs")

SEGS = ["S14red", "S14blue", "S7", "S16", "S17", "S18", "S20a", "S20b", "S20c",
        "S21", "S22", "S23", "S24", "S25", "S14test"]

N_PICK = 7
TW, TH = 300, 170      # 每格尺寸（1920x1088 → 300x170）


def probe(path):
    o = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v:0",
                        "-show_entries", "stream=nb_read_frames", "-of", "json", path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return int(json.loads(o)["streams"][0].get("nb_read_frames") or 0)


def latest_video(seg):
    d = os.path.join(VSR, seg)
    if not os.path.isdir(d):
        return None
    fs = [f for f in os.listdir(d) if f.endswith(".mp4")]
    if not fs:
        return None
    fs.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
    return os.path.join(d, fs[0]), fs[0]


def build(seg):
    got = latest_video(seg)
    if not got:
        print("  跳过 %s（无产物）" % seg)
        return None
    src, name = got

    n = probe(src)
    if n < 1:
        print("  跳过 %s（帧数 0）" % seg)
        return None

    # 均匀取 N_PICK 帧（含首尾）
    if n >= N_PICK:
        picks = sorted(set(round(i * (n - 1) / (N_PICK - 1)) for i in range(N_PICK)))
    else:
        picks = list(range(n))

    work = os.path.join(TMP, seg)
    os.makedirs(work, exist_ok=True)
    for f in os.listdir(work):
        os.remove(os.path.join(work, f))

    # 逐帧导出后自己拼图（比 ffmpeg tile 更可控）
    for p in picks:
        subprocess.run([FF, "-y", "-v", "error", "-i", src,
                        "-vf", "select='eq(n,%d)',scale=%d:%d:flags=lanczos" % (p, TW, TH),
                        "-fps_mode", "passthrough", "-frames:v", "1",
                        os.path.join(work, "f%03d.png" % p)], check=True)

    files = sorted(os.listdir(work), key=lambda x: int(x[1:4]))
    files = [f for f in files if f != "sheet.png"]

    cols = len(files)
    canvas = Image.new("RGB", (TW * cols, TH + 22), (18, 18, 18))
    d = ImageDraw.Draw(canvas)
    for i, f in enumerate(files):
        im = Image.open(os.path.join(work, f)).convert("RGB")
        canvas.paste(im, (i * TW, 22))
        d.text((i * TW + 4, 5), "#%s" % f[1:4], fill=(255, 255, 0))

    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, "%s_联系表.jpg" % seg)
    canvas.save(out, quality=90)

    sz = os.path.getsize(out) / 1024
    print("  %-9s %-42s %d 帧 → %d 格  %.0f KB" % (seg, name[:42], n, cols, sz))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", default=None)
    a = ap.parse_args()

    segs = a.seg or SEGS
    print("=== 生成验收联系表：%d 段 ===" % len(segs))
    print("%-9s %-42s %s" % ("段", "源文件", "结果"))
    print("-" * 88)
    outs = []
    for seg in segs:
        p = build(seg)
        if p:
            outs.append(p)

    print()
    print("输出目录：%s" % OUT)
    print("共 %d 张" % len(outs))
    return 0


if __name__ == "__main__":
    sys.exit(main())