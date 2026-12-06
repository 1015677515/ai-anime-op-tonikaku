# -*- coding: utf-8 -*-
"""重启 ComfyUI（杀掉监听 8189 的进程 → 用 launch_comfy.py 重新拉起 → 等就绪）。

为什么需要：长时间连续跑，显存碎片与显存泄漏累积，4 小时左右重启一次更稳。
只杀「监听 8189 的那个 PID」，不动其它 python 进程。

用法:
  python restart_comfy.py            # 重启并等待就绪
  python restart_comfy.py --dry      # 只打印将要杀谁
"""
import argparse
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

API = "http://127.0.0.1:8189"
PORT = 8189
AN = r"<PROJECT_ROOT>/_analysis"
PY = sys.executable

urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))


def is_ready(timeout=3):
    try:
        urllib.request.urlopen(API + "/queue", timeout=timeout).read(1)
        return True
    except Exception:
        return False


def pids_on_port():
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    pids = set()
    for line in out.splitlines():
        if (":%d " % PORT) in line and "LISTENING" in line.upper():
            parts = line.split()
            if parts and parts[-1].isdigit():
                pids.add(parts[-1])
    return sorted(pids)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    pids = pids_on_port()
    print("监听 %d 的 PID: %s" % (PORT, pids or "无"))
    if a.dry:
        return 0
    if pids:
        for pid in pids:
            r = subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            print("  taskkill %s → rc=%d %s" % (pid, r.returncode, (r.stdout or r.stderr or "").strip()[:120]))
        for _ in range(30):
            if not is_ready(1):
                break
            time.sleep(1)
        print("  端口已释放" if not is_ready(1) else "  !! 端口仍在响应")

    r = subprocess.run([PY, os.path.join(AN, "launch_comfy.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    print((r.stdout or "").strip()[-400:])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())