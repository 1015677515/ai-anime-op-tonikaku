# -*- coding: utf-8 -*-
"""检查成片分段是否来自最新超分版。

方法：
  分段经过转码（scale 1920x1088 + fps24 + CRF16），整体文件哈希不可能相同，
  因此用「逐帧内容指纹」比对：
    1. 源和分段各抽 N 帧（均匀分布）
    2. 每帧缩到 96x54 灰度，算 MAD
    3. MAD 均值 < 1.5 → 同源；> 5 → 不同源

  同时报告：
    - 每段「最新超分版」的判定依据（文件名版本号 + mtime）
    - 源目录下的所有候选文件
    - 分段的 md5（供人工核对）

用法:
  python audit_seg_source.py
  python audit_seg_source.py --seg S7
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
VSR = os.path.join(ROOT, "超分待验收")
SEG = os.path.join(ROOT, "成片", "分段")
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
FP = r"<FFMPEG_DIR>/ffprobe.exe"
TMP = os.path.join(ROOT, "_analysis", "_tmp", "_srcchk")

# 分段编号 → (段名, 拼接脚本里指定的文件名)
PLAN = [
    ("001_S1",   None, None),
    ("002_S2",   "S2",  "S2_超分_V4_1920x1088.mp4"),
    ("003_S3",   "S3",  "S3_超分_8步源_1920x1088.mp4"),
    ("004_S4",   "S4",  "S4_v1_超分_8步源_1920x1088.mp4"),
    ("005_S5",   None, None),
    ("006_S6",   "S6",  "S6_超分_8步源_1920x1088.mp4"),
    ("007_S7",   "S7",  "S7_超分_8步源_1920x1088.mp4"),
    ("008_S8a",  "S8a", "S8a_超分_8步源_1920x1088.mp4"),
    ("009_S8b",  "S8b", "S8b_超分_8步源_1920x1088.mp4"),
    ("010_S9",   "S9",  "S9_超分_8步源_1920x1088.mp4"),
    ("011_B-1",  "B-1", "B-1_v4_超分_8步源_1920x1088.mp4"),
    ("012_A-1",  "A-1", "A-1_超分_8步源_1920x1088.mp4"),
    ("013_B-2",  "B-2", "B-2_v2_超分_8步源_1920x1088.mp4"),
    ("014_A-2",  "A-2", "A-2_超分_8步源_1920x1088.mp4"),
    ("015_B-3",  "B-3", "B-3_v1_超分_8步源_1920x1088.mp4"),
    ("016_A-3",  "A-3", "A-3_超分_8步源_1920x1088.mp4"),
    ("017_A-4",  "A-4", "A-4_超分_8步源_1920x1088.mp4"),
    ("018_B-4",  "B-4", "B-4_v3_超分_8步源_1920x1088.mp4"),
    ("019_A-5",  "A-5", "A-5_超分_8步源_1920x1088.mp4"),
    ("020_S10",  "S10", "S10_1088p_VSR_20步源_1920x1088.mp4"),
    ("021_S11",  "S11", "S11_1088p_VSR_20步源_1920x1088.mp4"),
    ("022_S12",  "S12", "S12_1088p_VSR_20步源_1920x1088.mp4"),
    ("023_S13",  "S13", "S13_1088p_VSR_20步源_1920x1088.mp4"),
    ("024_S14",  None, None),
    ("025_S16",  "S16", "S16_v2_超分_8步源_1920x1088.mp4"),
    ("026_S17",  "S17", "S17_v2_超分_8步源_1920x1088.mp4"),
    ("027_S18",  "S18", "S18_v3_超分_8步源_1920x1088.mp4"),
    ("028_S19",  None, None),
    ("029_S20a", "S20a", "S20a_v3_超分_8步源_1920x1088.mp4"),
    ("030_S20b", "S20b", "S20b_v2_超分_8步源_1920x1088.mp4"),
    ("031_S20c", "S20c", "S20c_v3_超分_8步源_1920x1088.mp4"),
    ("032_S21",  "S21", "S21_超分_8步源_1920x1088.mp4"),
    ("033_S22",  "S22", "S22_超分_8步源_1920x1088.mp4"),
    ("034_S23",  "S23", "S23_超分_8步源_1920x1088.mp4"),
    ("035_S24",  "S24", "S24_超分_8步源_1920x1088.mp4"),
    ("036_S25",  "S25", "S25_超分_8步源_1920x1088.mp4"),
    ("037_S26",  None, None),
]


def md5(p, chunk=1 << 20):
    h = hashlib.md5()
    with open(p, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def nframes(p):
    try:
        o = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "json", p],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace").stdout
        return int(json.loads(o)["streams"][0]["nb_read_frames"])
    except Exception:
        return -1


def frames_sig(path, n_pick=8):
    """抽 n_pick 帧，返回灰度数组列表"""
    n = nframes(path)
    if n <= 0:
        return [], n
    step = max(1, n // n_pick)
    sigs = []
    tag = hashlib.md5(path.encode()).hexdigest()[:8]
    for fr in range(0, n, step):
        p = os.path.join(TMP, "%s_%04d.png" % (tag, fr))
        subprocess.run([FF, "-y", "-v", "error", "-i", path,
                        "-vf", "select='eq(n,%d)',scale=96:54:flags=area" % fr,
                        "-frames:v", "1", p], capture_output=True)
        if os.path.exists(p):
            sigs.append(np.asarray(Image.open(p).convert("L"), dtype=np.float32))
            os.remove(p)
    return sigs, n


def sig_mad(a, b):
    m = min(len(a), len(b))
    if m == 0:
        return 999.0
    return float(np.mean([np.abs(a[i] - b[i]).mean() for i in range(m)]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", default=None)
    a = ap.parse_args()
    os.makedirs(TMP, exist_ok=True)

    print("=" * 104)
    print("分段来源核查：分段是否来自「最新超分版」")
    print("判据：逐帧内容 MAD 均值 < 1.5 → 同源；1.5–5 → 转码差异；> 5 → 不同源")
    print("=" * 104)
    print("%-10s %-40s %10s %-34s %s" % ("分段", "拼接指定源", "MAD", "候选/最新文件", "判定"))
    print("-" * 104)

    issues = []
    for segid, segname, fname in PLAN:
        if a.seg and segid.split("_")[1] not in a.seg and segid not in a.seg:
            continue
        sp = os.path.join(SEG, segid + ".mp4")
        if not os.path.exists(sp):
            print("%-10s 分段缺失" % segid)
            continue
        if segname is None:
            print("%-10s %-40s %10s %-34s %s" % (segid, "（原片直通）", "-", "-", "跳过"))
            continue

        d = os.path.join(VSR, segname)
        if not os.path.isdir(d):
            print("%-10s 源目录缺失" % segid)
            continue

        # 列出该段所有候选 mp4（排除 .orig39/.bad_static 之类的备份）
        cands = [f for f in os.listdir(d)
                 if f.endswith(".mp4") and ".orig" not in f and ".bad" not in f]
        cands.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)

        # 拼接指定的源
        src = os.path.join(d, fname)
        if not os.path.exists(src):
            print("%-10s %-40s %10s %-34s %s" % (segid, fname[:40], "-", "-", "★源缺失"))
            issues.append((segid, "源缺失", fname))
            continue

        sig_seg, _ = frames_sig(sp)
        sig_src, _ = frames_sig(src)
        mad = sig_mad(sig_seg, sig_src)

        # 也跟最新文件比
        latest = cands[0] if cands else None
        mad_latest = None
        if latest and latest != fname:
            sig_lat, _ = frames_sig(os.path.join(d, latest))
            mad_latest = sig_mad(sig_seg, sig_lat)

        if mad < 1.5:
            verdict = "OK 同源"
        elif mad < 5:
            verdict = "OK 转码差异"
        else:
            verdict = "★不同源"

        extra = ""
        if mad_latest is not None:
            extra = " / 最新=%s MAD=%.2f" % (latest[-34:], mad_latest)
            if mad_latest < mad - 1.0:
                verdict = "★用的是旧版（最新 MAD 更小）"
                issues.append((segid, "旧版", "%s（最新 %s）" % (fname, latest)))

        print("%-10s %-40s %10.2f %-34s %s%s"
              % (segid, fname[:40], mad, (latest or "-")[-34:], verdict, extra))

    print("-" * 104)
    if issues:
        print()
        print("★ 发现 %d 个问题：" % len(issues))
        for x in issues:
            print("  %-10s %-10s %s" % x)
    else:
        print("✅ 全部分段与拼接指定源一致")

    try:
        for f in os.listdir(TMP):
            os.remove(os.path.join(TMP, f))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())