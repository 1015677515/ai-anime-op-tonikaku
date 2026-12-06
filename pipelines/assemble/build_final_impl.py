# -*- coding: utf-8 -*-
"""NCOP 成片拼接实现：35 段 → 38 个素材片 → 单一成片。

定稿要求（2026-12-01 用户确认）：
  1. S10–S13 用 1088p→VSR 版本（已裁到 36 帧）
  2. S16_v2（36 帧）完整顶替原 S15+S16，S15 不再使用
  3. A-1~A-5 与 B-1~B-4 按段表顺序
  4. 直通段（S1/S5/S19/S26）从原片母带取

统一规格：1920×1088 / 24fps / libx264 CRF16 / yuv420p
总帧数：2158 帧 / 89.92 秒

用法:
  python build_final_impl.py --dry
  python build_final_impl.py
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
VSR = os.path.join(ROOT, "超分待验收")
OUTDIR = os.path.join(ROOT, "成片")
TMP = os.path.join(ROOT, "_analysis", "_tmp", "_final")
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
FP = r"<FFMPEG_DIR>/ffprobe.exe"
ORIG = os.path.join(ROOT, "原片母带", "video_1080p.mp4")

W, H, FPS = 1920, 1088, 24

# (段名, 文件名或None, 期望帧数, 类型, 原片起始帧)
PLAN = [
    ("S1",    None, 168, "orig", 0),
    ("S2",    "S2_超分_V4_1920x1088.mp4", 141, "gen", None),
    ("S3",    "S3_超分_8步源_1920x1088.mp4", 144, "gen", None),
    ("S4",    "S4_v1_超分_8步源_1920x1088.mp4", 136, "gen", None),
    ("S5",    None, 20, "orig", 589),
    ("S6",    "S6_超分_8步源_1920x1088.mp4", 72, "gen", None),
    ("S7",    "S7_v2_超分_8步源_1920x1088.mp4", 67, "gen", None),
    ("S8a",   "S8a_超分_8步源_1920x1088.mp4", 60, "gen", None),
    ("S8b",   "S8b_超分_8步源_1920x1088.mp4", 60, "gen", None),
    ("S9",    "S9_超分_8步源_1920x1088.mp4", 29, "gen", None),

    ("B-1",   "B-1_v4_超分_8步源_1920x1088.mp4", 35, "gen", None),
    ("A-1",   "A-1_超分_8步源_1920x1088.mp4", 37, "gen", None),
    ("B-2",   "B-2_v2_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("A-2",   "A-2_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("B-3",   "B-3_v1_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("A-3",   "A-3_超分_8步源_1920x1088.mp4", 27, "gen", None),
    ("A-4",   "A-4_超分_8步源_1920x1088.mp4", 9, "gen", None),
    ("B-4",   "B-4_v3_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("A-5",   "A-5_超分_8步源_1920x1088.mp4", 36, "gen", None),

    ("S10",   "S10_1088p_VSR_20步源_1920x1088.mp4", 36, "gen", None),
    ("S11",   "S11_1088p_VSR_20步源_1920x1088.mp4", 36, "gen", None),
    ("S12",   "S12_1088p_VSR_20步源_1920x1088.mp4", 36, "gen", None),
    ("S13",   "S13_1088p_VSR_20步源_1920x1088.mp4", 36, "gen", None),

    ("S14",   None, 72, "interleave", None),

    ("S16",   "S16_v2_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("S17",   "S17_v2_超分_8步源_1920x1088.mp4", 16, "gen", None),
    ("S18",   "S18_v3_超分_8步源_1920x1088.mp4", 19, "gen", None),

    ("S19",   None, 323, "orig", 1472),

    ("S20a",  "S20a_v3_超分_8步源_1920x1088.mp4", 32, "gen", None),
    ("S20b",  "S20b_v2_超分_8步源_1920x1088.mp4", 13, "gen", None),
    ("S20c",  "S20c_v3_超分_8步源_1920x1088.mp4", 17, "gen", None),
    ("S21",   "S21_超分_8步源_1920x1088.mp4", 41, "gen", None),
    ("S22",   "S22_超分_8步源_1920x1088.mp4", 41, "gen", None),
    ("S23",   "S23_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("S24",   "S24_v1_超分_8步源_1920x1088.mp4", 36, "gen", None),
    ("S25",   "S25_v2_超分_8步源_1920x1088.mp4", 28, "gen", None),

    ("S26",   None, 119, "orig", 2039),
]

# S14 交替还原：(源段, 起始帧, 帧数)
S14_SEQ = [
    ("S14red",  0,  9),
    ("S14blue", 0,  9),
    ("S14red",  9,  9),
    ("S14blue", 9,  9),
    ("S14red",  18, 9),
    ("S14blue", 18, 9),
    ("S14red",  27, 18),
]
S14_FILES = {
    "S14red":  "S14red_v4_超分_8步源_1920x1088.mp4",
    "S14blue": "S14blue_v2_超分_8步源_1920x1088.mp4",
}


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)


def nframes(p):
    try:
        o = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "json", p],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace").stdout
        return int(json.loads(o)["streams"][0]["nb_read_frames"])
    except Exception:
        return -1


def norm_encode(src, dst, frames=None, fps=FPS):
    """统一转码到 1920x1088 / 24fps / yuv420p。frames 给定时只取前 N 帧。"""
    vf = "scale=%d:%d:flags=lanczos,fps=%d,setsar=1" % (W, H, fps)
    cmd = [FF, "-y", "-v", "error", "-i", src]
    if frames:
        cmd += ["-frames:v", str(frames)]
    cmd += ["-vf", vf, "-an",
            "-c:v", "libx264", "-crf", "16", "-preset", "medium",
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-movflags", "+faststart", dst]
    subprocess.run(cmd, check=True)
    return nframes(dst)


def extract_orig(start, frames, dst):
    """从母带按帧号截取（母带 23.976fps，按秒定位更稳）。"""
    # 用 select 按帧号精确截取，然后统一转码
    # ★ 关键：select 后必须 setpts 重置时间戳，否则 fps 滤镜会按旧时间戳丢帧
    vf = (r"select='between(n\,%d\,%d)',setpts=N/%d/TB,"
          "scale=%d:%d:flags=lanczos,fps=%d,setsar=1"
          % (start, start + frames - 1, FPS, W, H, FPS))
    cmd = [FF, "-y", "-v", "error", "-i", ORIG,
           "-vf", vf, "-an", "-fps_mode", "cfr",
           "-c:v", "libx264", "-crf", "16", "-preset", "medium",
           "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-frames:v", str(frames), "-movflags", "+faststart", dst]
    subprocess.run(cmd, check=True)
    return nframes(dst)


def extract_seg(src, start, frames, dst):
    """从生成产物里截取指定帧段（S14 交替还原用）。"""
    # ★ 关键：select 后必须 setpts 重置时间戳，否则 fps 滤镜会按旧时间戳丢帧
    vf = (r"select='between(n\,%d\,%d)',setpts=N/%d/TB,"
          "scale=%d:%d:flags=lanczos,fps=%d,setsar=1"
          % (start, start + frames - 1, FPS, W, H, FPS))
    cmd = [FF, "-y", "-v", "error", "-i", src,
           "-vf", vf, "-an", "-fps_mode", "cfr",
           "-c:v", "libx264", "-crf", "16", "-preset", "medium",
           "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-frames:v", str(frames), "-movflags", "+faststart", dst]
    subprocess.run(cmd, check=True)
    return nframes(dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--keep-parts", action="store_true", help="保留中间片段")
    a = ap.parse_args()

    if not os.path.exists(ORIG):
        print("★ 原片母带不存在：%s" % ORIG)
        return 1

    if os.path.isdir(TMP):
        shutil.rmtree(TMP)
    os.makedirs(TMP, exist_ok=True)
    os.makedirs(OUTDIR, exist_ok=True)

    total_exp = sum(p[2] for p in PLAN)
    print("=" * 90)
    print("成片拼接：%d 段 → %d 帧 / %.2f 秒" % (len(PLAN), total_exp, total_exp / FPS))
    print("规格：%dx%d  %d fps  libx264 CRF16  yuv420p" % (W, H, FPS))
    print("=" * 90)

    if a.dry:
        for seg, f, exp, kind, os_ in PLAN:
            print("  %-6s %-6s %4d 帧" % (seg, kind, exp))
        print("（--dry）")
        return 0

    parts = []
    idx = 0
    t_all = time.time()

    for seg, fname, exp, kind, ostart in PLAN:
        idx += 1
        dst = os.path.join(TMP, "%03d_%s.mp4" % (idx, seg))
        t0 = time.time()

        try:
            if kind == "gen":
                src = os.path.join(VSR, seg, fname)
                if not os.path.exists(src):
                    log("!! %s 源缺失 %s" % (seg, src))
                    return 2
                n = norm_encode(src, dst, frames=exp)
            elif kind == "orig":
                n = extract_orig(ostart, exp, dst)
            elif kind == "interleave":
                # S14：分 7 小段截取后拼接
                sub = []
                for j, (src_seg, s0, cnt) in enumerate(S14_SEQ):
                    sp = os.path.join(TMP, "_s14_%02d_%s_f%d.mp4" % (j, src_seg, s0))
                    srcp = os.path.join(VSR, src_seg, S14_FILES[src_seg])
                    if not os.path.exists(srcp):
                        log("!! S14 源缺失 %s" % srcp)
                        return 2
                    extract_seg(srcp, s0, cnt, sp)
                    sub.append(sp)
                lst = os.path.join(TMP, "_s14_list.txt")
                with open(lst, "w", encoding="utf-8", newline="\n") as fh:
                    for sp in sub:
                        fh.write("file '%s'\n" % sp.replace("\\", "/"))
                cmd = [FF, "-y", "-v", "error", "-f", "concat", "-safe", "0",
                       "-i", lst, "-c", "copy", dst]
                subprocess.run(cmd, check=True)
                n = nframes(dst)
            else:
                log("!! 未知类型 %s" % kind)
                return 3
        except subprocess.CalledProcessError as e:
            log("!! %s 处理失败：%s" % (seg, e))
            return 4

        cost = time.time() - t0
        flag = "OK" if n == exp else "★差 %+d" % (n - exp)
        log("%-6s %-10s %4d 帧  %5.1f s  %s" % (seg, kind, n, cost, flag))
        parts.append(dst)

    # 最终拼接
    log("")
    log("拼接 %d 个片段…" % len(parts))
    lst = os.path.join(TMP, "_final_list.txt")
    with open(lst, "w", encoding="utf-8", newline="\n") as fh:
        for p in parts:
            fh.write("file '%s'\n" % p.replace("\\", "/"))

    out = os.path.join(OUTDIR, "NCOP_替换成片_1920x1088_24fps.mp4")
    cmd = [FF, "-y", "-v", "error", "-f", "concat", "-safe", "0",
           "-i", lst, "-c", "copy", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)

    n_final = nframes(out)
    size = os.path.getsize(out) / 1048576
    dur = n_final / FPS
    log("")
    log("=" * 90)
    log("✅ 成片完成")
    log("   文件 %s" % out)
    log("   规格 %dx%d / %d fps" % (W, H, FPS))
    log("   帧数 %d（期望 %d）%s" % (n_final, total_exp,
                                    "OK" if n_final == total_exp else "★不符"))
    log("   时长 %.2f 秒" % dur)
    log("   大小 %.2f MB" % size)
    log("   总耗时 %.1f 分" % ((time.time() - t_all) / 60))
    log("=" * 90)

    if not a.keep_parts:
        shutil.rmtree(TMP, ignore_errors=True)
        log("   中间片段已清理")

    return 0 if n_final == total_exp else 5


if __name__ == "__main__":
    sys.exit(main())