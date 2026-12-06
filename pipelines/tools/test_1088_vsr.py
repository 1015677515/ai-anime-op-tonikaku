# -*- coding: utf-8 -*-
"""1088p 一采 → VSR 超分 → 输出 1088p（清晰度对比测试）。

测试目的：
  比较三条链路的清晰度
    A 1344x768 一采 → VSR×2 → lanczos 1920x1088   （现有成品，基准）
    B 1920x1088 一采 → 直接输出                     （原生高分辨率）
    C 1920x1088 一采 → VSR×2 → lanczos 1920x1088    （本次测试）

为什么可能有提升：
  VSR 用 AI 模型重建边缘，把 1920x1088 放大到 3840x2176 再缩回 1920x1088，
  相当于一次「超分→重采样」的锐化循环，边缘对比度可能增强。

输入（已归档）：
  一采待验收/S10/S10_1088p_20step_一采.mp4   36 帧
  一采待验收/S11/S11_1088p_20step_一采.mp4   36 帧
  一采待验收/S12/S12_1088p_20step_一采.mp4   36 帧
  一采待验收/S13/S13_1088p_20step_一采.mp4   36 帧

输出：
  A:/MiniMaxH3/output/video/NCOP_<段>_VSR1088_<帧数>f_1080p_00001_.mp4
  之后复制到 超分待验收/<段>/<段>_1088p_VSR_20步源_1920x1088.mp4

用法:
  python test_1088_vsr.py --dry
  python test_1088_vsr.py
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
AN = os.path.join(ROOT, "_analysis")
LOG = os.path.join(AN, "_batch_log.txt")
VSR_IN = os.path.join(ROOT, "一采待验收")
VSR_OUT = os.path.join(ROOT, "超分待验收")
OUTVID = r"A:/MiniMaxH3/output/video"
PY = sys.executable
API = "http://127.0.0.1:8189"

urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

# (段, 角色, 帧数, 一采文件名)
PLAN = [
    ("S10", "CDE", 36, "S10_1088p_20step_一采.mp4"),
    ("S11", "FG",  36, "S11_1088p_20step_一采.mp4"),
    ("S12", "CDE", 36, "S12_1088p_20step_一采.mp4"),
    ("S13", "FG",  36, "S13_1088p_20step_一采.mp4"),
]


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def qstate():
    try:
        q = json.load(urllib.request.urlopen(API + "/queue", timeout=10))
        return len(q["queue_running"]), len(q["queue_pending"])
    except Exception:
        return -1, -1


def gpu():
    try:
        o = subprocess.run(["nvidia-smi",
                            "--query-gpu=memory.used,temperature.gpu,utilization.gpu",
                            "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=15).stdout.strip()
        a, b, c = [x.strip() for x in o.split(",")]
        return int(a), int(b), int(c)
    except Exception:
        return -1, -1, -1


def run_one(seg, who, frames, fname):
    src = os.path.join(VSR_IN, seg, fname)
    if not os.path.exists(src):
        log("!! %s 输入缺失：%s" % (seg, src))
        return False

    prefix = "video/NCOP_%s_VSR1088_%df_1080p" % (seg, frames)
    log("=== %s  VSR 测试  %d 帧  输入 %s ===" % (seg, frames, fname))

    cmd = [PY, os.path.join(AN, "vsr_pass.py"),
           "--seg", seg, "--who", who, "--frames", str(frames),
           "--in-name", src,
           "--vsr-scale", "2.0", "--quality", "ULTRA", "--strength", "1.0",
           "--out-w", "1920", "--out-h", "1088",
           "--prefix", prefix, "--submit"]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    tail = (r.stdout or "").strip().splitlines()[-3:]
    log("  提交 rc=%d  %s" % (r.returncode, " | ".join(tail)))
    if r.returncode != 0:
        return False

    started = False
    confirm = 0
    while True:
        rr, pp = qstate()
        if rr > 0 or pp > 0:
            started, confirm = True, 0
        elif started:
            confirm += 1
            if confirm >= 3:
                break
        if time.time() - t0 > 1800:
            log("!! %s 超时 30 分钟" % seg)
            return False
        time.sleep(15)

    cost = int(time.time() - t0)
    hs = glob.glob(os.path.join(OUTVID, "NCOP_%s_VSR1088_*.mp4" % seg))
    prod = max(hs, key=os.path.getmtime) if hs else None
    log("  ✅ %s VSR 完成：%d 秒  产物 %s"
        % (seg, cost, os.path.basename(prod) if prod else "!! 未找到"))

    if prod:
        d = os.path.join(VSR_OUT, seg)
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, "%s_1088p_VSR_20步源_1920x1088.mp4" % seg)
        shutil.copy2(prod, dst)
        log("  归档 → %s  %.2f MB" % (os.path.basename(dst), os.path.getsize(dst)/1048576))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", action="append", default=None)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    plan = [p for p in PLAN if not a.seg or p[0] in a.seg]

    print("=" * 84)
    print("1088p 一采 → VSR×2 → 1920x1088（清晰度对比测试）")
    print("%-6s %-6s %6s %s" % ("段", "角色", "帧数", "输入文件"))
    print("-" * 84)
    for seg, who, fr, fn in plan:
        ok = "OK" if os.path.exists(os.path.join(VSR_IN, seg, fn)) else "★缺失"
        print("%-6s %-6s %6d %-40s %s" % (seg, who, fr, fn, ok))
    print("=" * 84)
    if a.dry:
        print("（--dry，未执行）")
        return 0

    log("########## 1088p→VSR 清晰度测试开始 ##########")
    for seg, who, fr, fn in plan:
        while qstate() != (0, 0):
            time.sleep(20)
        run_one(seg, who, fr, fn)
        # 段间短暂散热
        time.sleep(30)

    log("########## 1088p→VSR 测试结束 ##########")
    return 0


if __name__ == "__main__":
    sys.exit(main())