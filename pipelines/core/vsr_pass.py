#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""S2 超分：二采 mp4 → RTX VSR 2× ULTRA → lanczos 缩回 1920×1080

输入：一采未验收/S2 的二采产物 1536×864 / 141 帧
输出：三采/超分/S2_1080p.mp4

按手册 §6.2 推荐配置：VSR scale 2 / ULTRA / strength 1.0 / 8-bit RGB，crop disabled。
按 §6.3.3 经验档：141 帧 @ 3072×1728 低于已实测的 158 帧 @ 3840×2176 → 不分批。

用法:
    python vsr_pass.py --seg S2 --frames 141          # 核对，不提交
    python vsr_pass.py --seg S2 --frames 141 --submit
"""
import argparse
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
INPUT = r"A:/Qwen-Image-2.1/ComfyUI_windows_portable/ComfyUI/input"
OUTDIR = r"A:/MiniMaxH3/output/video"


def _pick_api():
    for p in (8189, 8188, 8190, 8187):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/queue" % p, timeout=2).read(1)
            return "http://127.0.0.1:%d" % p
        except Exception:
            continue
    return "http://127.0.0.1:8189"


API = _pick_api()
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))


def post(path, payload, timeout=180):
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode("utf-8"),
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read().decode("utf-8")
        return json.loads(b) if b.strip() else {}


def get(path, timeout=30):
    with urllib.request.urlopen(API + path, timeout=timeout) as r:
        b = r.read().decode("utf-8")
        return json.loads(b) if b.strip() else {}


def probe(path):
    import subprocess
    fp = r"<FFMPEG_DIR>/ffprobe.exe"
    o = subprocess.run([fp, "-v", "error", "-count_frames", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,nb_read_frames,r_frame_rate,duration",
                        "-of", "json", path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace").stdout
    return json.loads(o)["streams"][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", required=True)
    ap.add_argument("--who", default="A")
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--in-name", default=None, help="二采文件名，默认自动找")
    ap.add_argument("--vsr-scale", type=float, default=2.0)
    ap.add_argument("--quality", default="ULTRA")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--encoding", default="8-bit RGB")
    ap.add_argument("--out-w", type=int, default=1920)
    ap.add_argument("--out-h", type=int, default=1088)
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--prefix", default=None)
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--submit", action="store_true")
    a = ap.parse_args()

    # --who 支持 "A" / "A,B" / "AB" / "CDE"；紧凑写法按单字母拆开
    raw = a.who.replace("+", ",").replace("/", ",").replace(" ", ",")
    parts = [x.strip().upper() for x in raw.split(",") if x.strip()]
    exp = []
    for w in parts:
        if len(w) > 1 and w.isalpha():
            exp.extend(list(w))
        else:
            exp.append(w)
    who_tag = "".join(dict.fromkeys(exp))
    a.prefix = a.prefix or "video/NCOP_%s_%s_%df_1080p" % (a.seg, who_tag, a.frames)

    # 找输入源：--in-name 支持「文件名（在 OUTDIR）」或「绝对路径」
    src = None
    if a.in_name:
        if os.path.isabs(a.in_name) and os.path.exists(a.in_name):
            src = a.in_name
        else:
            cand = os.path.join(OUTDIR, a.in_name)
            if os.path.exists(cand):
                src = cand
    if not src:
        pat = "NCOP_%s_%s_%df_2cai" % (a.seg, a.who, a.frames)
        hits = [f for f in os.listdir(OUTDIR) if f.startswith(pat) and f.endswith(".mp4")]
        if not hits:
            print("!! 找不到二采产物（前缀 %s）在 %s" % (pat, OUTDIR))
            return 2
        hits.sort(key=lambda f: os.path.getmtime(os.path.join(OUTDIR, f)))
        src = os.path.join(OUTDIR, hits[-1])
        if len(hits) > 1:
            print("  多个二采产物，取最新: %s" % hits[-1])

    st = probe(src)
    w, h, n = int(st["width"]), int(st["height"]), int(st.get("nb_read_frames") or 0)
    print("=== 超分核对 ===")
    print("  段 / 角色    %s / %s" % (a.seg, a.who))
    print("  输入         %s" % os.path.basename(src))
    print("               %dx%d / %s fps / %d 帧 / %s s / %.2f MB"
          % (w, h, st.get("r_frame_rate"), n, st.get("duration"),
             os.path.getsize(src) / 1048576))
    print("  VSR          scale ×%.1f / %s / strength %.2f / %s"
          % (a.vsr_scale, a.quality, a.strength, a.encoding))
    print("               输出 %dx%d" % (int(w * a.vsr_scale), int(h * a.vsr_scale)))
    print("  缩回         lanczos → %dx%d（crop disabled）" % (a.out_w, a.out_h))
    print("  分批         否（141 帧 @ %d×%d 低于已实测档 158 帧 @ 3840×2176）"
          % (int(w * a.vsr_scale), int(h * a.vsr_scale)))
    print("  输出         %s → %s" % (a.prefix, OUTDIR))

    name = "ncop_%s_2cai.mp4" % a.seg
    dst = os.path.join(INPUT, name)
    if not (os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src)):
        shutil.copy2(src, dst)
        print("  复制到 input: %s (%.2f MB)" % (name, os.path.getsize(dst) / 1048576))

    wf = {
        "1": {"class_type": "LoadVideo", "inputs": {"file": name}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "RTXVideoSuperResolution",
              "inputs": {"images": ["2", 0],
                         "resize_type": "scale by multiplier",
                         "resize_type.scale": a.vsr_scale,
                         "quality": a.quality,
                         "strength": a.strength,
                         "image_encoding": a.encoding}},
        "4": {"class_type": "ImageScale",
              "inputs": {"image": ["3", 0], "upscale_method": "lanczos",
                         "width": a.out_w, "height": a.out_h, "crop": "disabled"}},
        "5": {"class_type": "CreateVideo",
              "inputs": {"images": ["4", 0], "fps": a.fps}},
        "6": {"class_type": "SaveVideo",
              "inputs": {"video": ["5", 0], "filename_prefix": a.prefix,
                         "format": "mp4", "codec": "h264", "crf": 16.0}},
    }

    if a.json_only:
        print("\n" + json.dumps(wf, ensure_ascii=False, indent=1))
        return 0
    if not a.submit:
        print("\n（未加 --submit，未提交）")
        return 0

    q = get("/queue")
    if len(q.get("queue_running", [])) + len(q.get("queue_pending", [])):
        print("!! 队列非空")
        return 4
    try:
        res = post("/prompt", {"prompt": wf, "client_id": "ncop_vsr_%s" % a.seg})
    except urllib.error.HTTPError as e:
        print("!! HTTP %s: %s" % (e.code, e.read().decode("utf-8")[:2000]))
        return 5
    if res.get("node_errors"):
        print("!! 节点错误:\n%s" % json.dumps(res["node_errors"], ensure_ascii=False, indent=1)[:2500])
        return 6
    print("\n  已提交 %s   prompt_id=%s" % (time.strftime("%H:%M:%S"), res.get("prompt_id")))
    return 0


if __name__ == "__main__":
    sys.exit(main())