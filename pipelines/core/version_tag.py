# -*- coding: utf-8 -*-
"""版本标记与完成判定：确保同一段同一提示词版本只成功跑一次。

核心概念
--------
**版本键（version_key）** = `<段名>@<提示词版本>`
    例：A-5@v2、B-1@v4、S4@v1

**完成标记（marker）** = `_analysis/_done/<段名>@<版本>.json`
    内容：完成时刻、提示词文件、提示词 hash、产物路径、耗时

为什么需要
----------
V1/V2 的 has_result() 只看「有没有 1080p 产物」，导致三个问题：
  1. 改提示词重跑 → 旧产物还在 → 被判已完成 → 重跑被跳过
  2. 同一段跑了 v1 又跑 v2 → 两个产物同名（NCOP_A-5_A_39f_1cai）
     → 后一个覆盖/混淆前一个，无法区分版本
  3. 无法回答「这段是用哪版提示词生成的」

解法
----
  1. 产物文件名加入版本号：NCOP_A-5_v2_A_39f_1cai_00001_.mp4
  2. 完成后写 _done/A-5@v2.json，记录提示词 hash
  3. has_result() 改为查 marker，而非查文件存在
  4. 提示词内容变了 → hash 变了 → 版本键变了 → 视为新任务

用法
----
  python version_tag.py --seg A-5                      # 打印该段的版本键与状态
  python version_tag.py --list                          # 列出所有段的版本状态
  python version_tag.py --mark A-5 --artifact <path>    # 手工标记完成
  python version_tag.py --unmark A-5                    # 撤销标记（强制重跑）
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
AN = os.path.join(ROOT, "_analysis")
PROMPTS = os.path.join(AN, "prompts")
DONE_DIR = os.path.join(AN, "_done")
VSR_DIR = os.path.join(ROOT, "超分待验收")
OUTDIRS = [r"A:/MiniMaxH3/output/video", r"A:/MiniMaxH3/output"]


def ensure_done_dir():
    os.makedirs(DONE_DIR, exist_ok=True)


def prompt_file(seg):
    """取该段最新版本的提示词文件名"""
    hs = [f for f in os.listdir(PROMPTS)
          if f.startswith(seg + "_v") and f.endswith(".txt")]
    if not hs:
        return None
    hs.sort(key=lambda x: int(x.split("_v")[1].split(".")[0]))
    return hs[-1]


def version_of(seg):
    """从提示词文件名解析版本号，返回 'v2' 这样的字符串；无提示词返回 None"""
    f = prompt_file(seg)
    if not f:
        return None
    return "v" + f.split("_v")[1].split(".")[0]


def prompt_hash(seg):
    f = prompt_file(seg)
    if not f:
        return None
    data = open(os.path.join(PROMPTS, f), "rb").read()
    return hashlib.sha256(data).hexdigest()[:16]


def version_key(seg):
    """版本键：A-5@v2"""
    v = version_of(seg)
    return None if not v else "%s@%s" % (seg, v)


def marker_path(seg):
    k = version_key(seg)
    if not k:
        return None
    return os.path.join(DONE_DIR, k.replace("@", "_at_") + ".json")


def is_done(seg):
    """该段**当前提示词版本**是否已完成"""
    p = marker_path(seg)
    if not p or not os.path.exists(p):
        return False
    try:
        m = json.load(open(p, encoding="utf-8"))
    except Exception:
        return False
    # hash 校验：提示词改过就不算完成
    if m.get("prompt_hash") != prompt_hash(seg):
        return False
    return True


def get_marker(seg):
    p = marker_path(seg)
    if not p or not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


def write_marker(seg, artifact, extra=None):
    ensure_done_dir()
    p = marker_path(seg)
    if not p:
        return None
    rec = {
        "seg": seg,
        "version": version_of(seg),
        "version_key": version_key(seg),
        "prompt_file": prompt_file(seg),
        "prompt_hash": prompt_hash(seg),
        "artifact": artifact,
        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if extra:
        rec.update(extra)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    return p


def clear_marker(seg):
    p = marker_path(seg)
    if p and os.path.exists(p):
        os.remove(p)
        return True
    return False


def find_artifact(seg, deliver):
    """查找该段产物；带版本号的优先"""
    v = version_of(seg) or ""
    pats = [
        os.path.join(VSR_DIR, seg, "%s_%s_超分_*.mp4" % (seg, v)),
        os.path.join(VSR_DIR, seg, "%s_超分_*.mp4" % seg),
    ]
    for pat in pats:
        hs = glob.glob(pat)
        if hs:
            return max(hs, key=os.path.getmtime)
    for od in OUTDIRS:
        for pat in ("NCOP_%s_%s_*_%df_1080p_*.mp4" % (seg, v, deliver),
                    "NCOP_%s_*_%df_1080p_*.mp4" % (seg, deliver)):
            hs = glob.glob(os.path.join(od, pat))
            if hs:
                return max(hs, key=os.path.getmtime)
    return None


def artifact_prefix(seg, who, frames, kind):
    """生成带版本号的 filename_prefix
    kind: '1cai' → video/NCOP_A-5_v2_A_39f_1cai
    """
    v = version_of(seg) or "v0"
    tag = who.replace(",", "")
    return "video/NCOP_%s_%s_%s_%df_%s" % (seg, v, tag, frames, kind)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", default=None)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--mark", default=None)
    ap.add_argument("--artifact", default=None)
    ap.add_argument("--unmark", default=None)
    ap.add_argument("--deliver", type=int, default=None)
    a = ap.parse_args()

    if a.unmark:
        ok = clear_marker(a.unmark)
        print("%s 标记已撤销" % a.unmark if ok else "%s 无标记" % a.unmark)
        return 0

    if a.mark:
        seg = a.mark
        art = a.artifact or find_artifact(seg, a.deliver or 0)
        p = write_marker(seg, art)
        print("已标记：%s" % p)
        print("  版本键：%s" % version_key(seg))
        print("  产物：%s" % art)
        return 0

    if a.list:
        ensure_done_dir()
        print("%-8s %-6s %-18s %-8s %s" % ("段", "版本", "版本键", "状态", "标记文件"))
        print("-" * 78)
        segs = set()
        for f in os.listdir(PROMPTS):
            m = re.match(r"^(.+?)_v\d+\.txt$", f)
            if m:
                segs.add(m.group(1))
        for seg in sorted(segs):
            k = version_key(seg)
            st = "✅完成" if is_done(seg) else "待跑"
            mp = marker_path(seg)
            print("%-8s %-6s %-18s %-8s %s"
                  % (seg, version_of(seg), k, st,
                     os.path.basename(mp) if mp and os.path.exists(mp) else "—"))
        return 0

    if a.seg:
        seg = a.seg
        print("段：%s" % seg)
        print("  提示词：%s" % prompt_file(seg))
        print("  版本：%s" % version_of(seg))
        print("  版本键：%s" % version_key(seg))
        print("  提示词 hash：%s" % prompt_hash(seg))
        print("  完成标记：%s" % (marker_path(seg) or "—"))
        print("  是否完成：%s" % ("是" if is_done(seg) else "否"))
        m = get_marker(seg)
        if m:
            print("  完成记录：")
            for k, v in m.items():
                print("    %-14s %s" % (k, v))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())