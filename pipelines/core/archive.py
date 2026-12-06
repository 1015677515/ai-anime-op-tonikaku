#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按镜头自动归档：一采待验收 / 二采待验收 / 超分待验收，每段一个文件夹。

文件名规范：<段>_<阶段>_<步数或来源>_<分辨率>.mp4

用法:
    python archive.py --seg S2                     # 归档该段所有已出产物
    python archive.py --all                        # 归档全部段
"""
import argparse
import glob
import os
import re
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
OUT = r"A:/MiniMaxH3/output/video"

# (阶段, 目录)
STAGES = {
    "1cai": "一采待验收",
    "2cai": "二采待验收",
    "1080p": "超分待验收",
}

# 支持两种命名：
#   旧：NCOP_A-5_A_39f_1cai_00001_.mp4
#   新：NCOP_A-5_v2_A_39f_1cai_00001_.mp4   ← 带提示词版本号
PAT = re.compile(r"^NCOP_(?P<seg>[A-Za-z0-9\-]+)_"
                 r"(?:(?P<ver>v\d+)_)?"
                 r"(?P<who>[A-Z]+)_(?P<frames>\d+)f"
                 r"(?:_(?P<tag>[A-Za-z0-9_]+?))?_(?P<idx>\d+)_?\.mp4$")


def probe_size(path):
    """读实际分辨率，用于归档命名"""
    import subprocess
    fp = r"<FFMPEG_DIR>/ffprobe.exe"
    try:
        o = subprocess.run([fp, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=60).stdout.strip()
        w, h = o.split(",")[:2]
        return "%sx%s" % (w, h)
    except Exception:
        return "unknown"


def classify(fname, path=None):
    """解析产物文件名，返回 (段, 阶段, 目标名) 或 None

    归档命名规则（2026-11-30 加版本号）：
      <段>_<版本>_一采_<步数>_<尺寸>.mp4
      <段>_<版本>_超分_<来源>_<尺寸>.mp4
    无版本号的旧产物保持原命名（<段>_一采_...），兼容历史文件。
    """
    m = PAT.match(fname)
    if not m:
        return None
    seg = m.group("seg")
    ver = m.group("ver") or ""      # 如 "v4"，旧产物为空
    vtag = (ver + "_") if ver else ""
    tag = m.group("tag") or ""
    frames = int(m.group("frames"))
    size = probe_size(path) if path else "?"

    if tag.startswith("1cai"):
        stage = "1cai"
        steps = "20步" if "20step" in tag else "8步"
        name = "%s_%s一采_%s_%s.mp4" % (seg, vtag, steps, size)
    elif tag.startswith("2cai"):
        stage = "2cai"
        src = "20步源" if "20step" in tag else "8步源"
        name = "%s_%s二采_%s_%s.mp4" % (seg, vtag, src, size)
    elif tag.startswith("1080p"):
        stage = "1080p"
        src = "20步源" if "20step" in tag else "8步源"
        name = "%s_%s超分_%s_%s.mp4" % (seg, vtag, src, size)
    elif tag is None:
        # 最早那版没有 tag 的裸产物，是首次单独跑的一采
        stage = "1cai"
        name = "%s_一采_8步v0_%s.mp4" % (seg, size)
    else:
        return None
    return seg, stage, name


def archive(segs=None):
    moved = []
    for p in sorted(glob.glob(os.path.join(OUT, "NCOP_*.mp4")), key=os.path.getmtime):
        fname = os.path.basename(p)
        r = classify(fname, p)
        if not r:
            continue
        seg, stage, name = r
        if segs and seg not in segs:
            continue
        d = os.path.join(ROOT, STAGES[stage], seg)
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, name)
        if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(p):
            continue
        shutil.copy2(p, dst)
        moved.append((stage, seg, name, os.path.getsize(dst)))
    return moved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", default=None)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    segs = None if a.all else (a.seg or None)
    mv = archive(segs)
    if not mv:
        print("没有需要归档的产物")
        return 0
    for stage, seg, name, sz in mv:
        print("%-8s %-4s %-44s %.2f MB" % (STAGES[stage], seg, name, sz / 1048576))
    print("\n共 %d 个" % len(mv))
    return 0


if __name__ == "__main__":
    sys.exit(main())