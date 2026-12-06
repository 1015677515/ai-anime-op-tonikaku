# -*- coding: utf-8 -*-
"""裁尾：把一采多跑的尾部帧切掉，使帧数 = 交付帧数。

例：S3 一采 length=158，交付 144 → 裁尾 14 帧。

用法:
  python trim_tail.py --seg S3 --in-name "NCOP_S3_A_158f_1cai_00001_.mp4" --frames 144
  python trim_tail.py --seg S3 --in-name "..." --frames 144 --out-name "NCOP_S3_A_144f_1cai_00001_.mp4"
"""
import argparse
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")

OUTS = [r"A:/MiniMaxH3/output/video", r"A:/MiniMaxH3/output",
        r"A:/Qwen-Image-2.1/ComfyUI_windows_portable/ComfyUI/output/video"]
FF = r"<FFMPEG_DIR>/ffmpeg.exe"
FP = r"<FFMPEG_DIR>/ffprobe.exe"


def find(name):
    for d in OUTS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def probe(path):
    o = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,nb_read_frames,r_frame_rate,duration",
                        "-of", "json", path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace").stdout
    return json.loads(o)["streams"][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", required=True)
    ap.add_argument("--in-name", required=True)
    ap.add_argument("--frames", type=int, required=True, help="要保留的帧数（交付帧数）")
    ap.add_argument("--out-name", default=None)
    a = ap.parse_args()

    src = find(a.in_name)
    if not src:
        print("!! 找不到输入：%s（查过 %s）" % (a.in_name, OUTS))
        return 2
    st = probe(src)
    have = int(st.get("nb_read_frames") or 0)
    print("=== 裁尾 ===")
    print("  输入  %s   %sx%s  %d 帧  %s s" % (os.path.basename(src), st["width"], st["height"],
                                              have, st["duration"]))
    print("  保留  %d 帧（裁掉尾部 %d 帧）" % (a.frames, have - a.frames))
    if have < a.frames:
        print("!! 输入帧数 %d 少于目标 %d，不裁" % (have, a.frames))
        return 3

    out_name = a.out_name or ("%s_trim%d.mp4" % (a.seg, a.frames))
    # ★ 输出统一落工作区 _work/：A:/MiniMaxH3/output/video 由 ComfyUI 独占写入，外部写入会 Permission denied
    work = r"<PROJECT_ROOT>/_analysis/_work"
    os.makedirs(work, exist_ok=True)
    dst = os.path.join(work, out_name)
    r = subprocess.run([FF, "-y", "-v", "error", "-i", src, "-frames:v", str(a.frames),
                        "-c:v", "libx264", "-crf", "16", "-preset", "medium",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", dst],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("!! ffmpeg 失败: %s" % (r.stderr or "")[-600:])
        return 4
    st2 = probe(dst)
    got = int(st2.get("nb_read_frames") or 0)
    print("  输出  %s   %d 帧  %s s   %s" % (out_name, got, st2["duration"],
                                            "OK" if got == a.frames else "**失败**"))
    print("RESULT_OUT=%s" % dst)
    return 0 if got == a.frames else 5


if __name__ == "__main__":
    sys.exit(main())