#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""启动 ComfyUI 并完全脱离宿主进程树（DETACHED_PROCESS）。

之前的坑：
  nohup ... & + disown  → 父 bash job 结束时子进程也跟着退出
  pwsh Start-Process 前台调用 → ops_bash 卡到超时

正确做法：subprocess.Popen + DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

用法:
    python launch_comfy.py            # 启动并等待就绪（最多 120 秒）
    python launch_comfy.py --no-wait  # 只启动
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

PY = r"A:/Qwen-Image-2.1/ComfyUI_windows_portable/python_embeded/python.exe"
CWD = r"A:/Qwen-Image-2.1/ComfyUI_windows_portable"
LOG = r"A:/MiniMaxH3/_logs/comfy_detached.log"
ERRLOG = r"A:/MiniMaxH3/_logs/comfy_detached_err.log"

ARGS = [
    "-s", "ComfyUI/main.py",
    "--port", "8189",
    "--disable-pinned-memory",
    "--disable-smart-memory",
    "--preview-method", "none",
    "--enable-triton-backend",
    "--output-directory", "A:/MiniMaxH3/output",
]

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000


def is_ready(timeout=3):
    try:
        urllib.request.urlopen("http://127.0.0.1:8189/queue", timeout=timeout).read(1)
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-wait", action="store_true")
    a = ap.parse_args()

    if is_ready():
        print("已在运行（8189 可访问）")
        return 0

    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    fo = open(LOG, "wb")
    fe = open(ERRLOG, "wb")

    env = os.environ.copy()
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

    p = subprocess.Popen(
        [PY] + ARGS,
        cwd=CWD,
        stdout=fo,
        stderr=fe,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
    print("已启动 PID=%d（完全脱离宿主）" % p.pid)
    print("  日志: %s" % LOG)
    print("  错误: %s" % ERRLOG)

    if a.no_wait:
        return 0

    # 轮询就绪
    for i in range(1, 61):
        if is_ready():
            print("就绪（%d 次探测 / 约 %d 秒）" % (i, i * 2))
            return 0
        if p.poll() is not None:
            print("!! 进程已退出，退出码 %s" % p.returncode)
            print("   查看错误日志: %s" % ERRLOG)
            return 1
        time.sleep(2)

    print("超时 120 秒未就绪")
    return 2


if __name__ == "__main__":
    sys.exit(main())