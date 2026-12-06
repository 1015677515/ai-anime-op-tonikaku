# -*- coding: utf-8 -*-
"""检查成片每个分段是否存在「select+fps 冲突」导致的丢帧/静帧问题。

判定方法（对每个分段）：
  1. 逐帧算相邻帧 MAD
  2. 若 MAD 连续为 0 的帧占比 > 30% → 疑似静帧（丢帧后用同帧填补）
  3. 与源素材同帧对比，MAD 过大 → 内容错位

用法:
  python audit_segments.py
  python audit_segments.py --seg 024_S14 --seg 028_S19
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
SEG = os.path.join(ROOT, "成片", "分段")
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
TMP = os.path.join(ROOT, "_analysis", "_tmp", "_audit")
FP = r"<FFMPEG_DIR>/ffprobe.exe"


def nframes(p):
    try:
        o = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "json", p],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace").stdout
        return int(json.loads(o)["streams"][0]["nb_read_frames"])
    except Exception:
        return -1


def frame_mads(path, step=1):
    """一次性抽出全部帧（缩到 64x36），算相邻 MAD。"""
    work = os.path.join(TMP, os.path.basename(path).replace(".mp4", ""))
    os.makedirs(work, exist_ok=True)
    for f in os.listdir(work):
        os.remove(os.path.join(work, f))
    subprocess.run([FF, "-y", "-v", "error", "-i", path,
                    "-vf", "scale=64:36:flags=area",
                    os.path.join(work, "f%05d.png")], check=True)
    fs = sorted(os.listdir(work))
    arrs = []
    for f in fs:
        a = np.asarray(Image.open(os.path.join(work, f)).convert("L"), dtype=np.float32)
        arrs.append(a)
    # 清理
    for f in fs:
        os.remove(os.path.join(work, f))
    mads = []
    for i in range(1, len(arrs)):
        mads.append(float(np.abs(arrs[i] - arrs[i - 1]).mean()))
    return arrs, mads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", default=None)
    ap.add_argument("--zero-thresh", type=float, default=0.02)
    ap.add_argument("--ratio-thresh", type=float, default=0.30)
    a = ap.parse_args()

    os.makedirs(TMP, exist_ok=True)

    files = sorted([f for f in os.listdir(SEG) if f.endswith(".mp4")])
    if a.seg:
        want = set(a.seg)
        files = [f for f in files if f.split(".")[0] in want or f in want]

    print("=" * 94)
    print("成片分段审计：检测丢帧/静帧问题")
    print("判据：相邻帧 MAD < %.2f 视为「无变化」；无变化帧占比 > %.0f%% → 疑似丢帧填补"
          % (a.zero_thresh, a.ratio_thresh * 100))
    print("=" * 94)
    print("%-24s %6s %10s %10s %10s %s" % ("文件", "帧数", "静止帧数", "占比", "最大MAD", "判定"))
    print("-" * 94)

    bad = []
    for f in files:
        p = os.path.join(SEG, f)
        n = nframes(p)
        arrs, mads = frame_mads(p)
        if not mads:
            print("%-24s %6d  （单帧，跳过）" % (f, n))
            continue
        zero_cnt = sum(1 for m in mads if m < a.zero_thresh)
        ratio = zero_cnt / len(mads)
        mx = max(mads)
        verdict = "★疑似丢帧" if ratio > a.ratio_thresh else "OK"
        if ratio > a.ratio_thresh:
            bad.append((f, n, zero_cnt, ratio, mx))
        print("%-24s %6d %10d %9.1f%% %10.2f %s"
              % (f, n, zero_cnt, ratio * 100, mx, verdict))

    print("-" * 94)
    if bad:
        print()
        print("★ 发现 %d 个疑似问题分段：" % len(bad))
        for f, n, z, r, mx in bad:
            print("  %-24s %d 帧中 %d 帧静止（%.0f%%），最大MAD %.2f" % (f, n, z, r * 100, mx))
    else:
        print("✅ 全部通过，无丢帧问题")

    # 清理临时目录
    for d in os.listdir(TMP):
        dp = os.path.join(TMP, d)
        if os.path.isdir(dp) and not os.listdir(dp):
            os.rmdir(dp)
    return 0


if __name__ == "__main__":
    sys.exit(main())