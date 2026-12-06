# -*- coding: utf-8 -*-
"""夜跑调度器 V2：任务清单外置、可独立控制提交内容、断点续跑。

相对 V1 的改进：
  1. 任务不写在代码里 —— 全部来自 tasks.json，改任务只改 JSON
  2. 支持 --only 精确指定本次跑哪些段
  3. 支持 --batch 按批次名跑
  4. 支持 --priority 只跑某优先级（1=重跑 / 5=新段）
  5. 断点续跑 —— 进度写入 _progress.json，重启自动跳过已完成段
  6. 已完成判定同时看 output 和归档目录（修 V1 的 has_result 缺陷）
  7. REDO 不再重复打印（V1 缺陷）
  8. 结构化日志 _batch.jsonl，便于解析
  9. 4 小时重启可配置是否等待
  10. 空转时自动退出（不再死循环等提示词）

用法:
  python run_batch_v2.py --batch 2026-11-30_reto          # 按批次跑
  python run_batch_v2.py --only A-5,B-1,S4                # 只跑指定段
  python run_batch_v2.py --priority 1                     # 只跑重跑段
  python run_batch_v2.py --list                           # 只看清单
  python run_batch_v2.py --reset-progress                 # 清空进度
  python run_batch_v2.py --dry                            # 只打印将提交什么
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
AN = os.path.join(ROOT, "_analysis")
TASKS = os.path.join(AN, "tasks.json")
PROGRESS = os.path.join(AN, "_progress.json")
JSONL = os.path.join(AN, "_batch.jsonl")
LOG = os.path.join(AN, "_batch_log.txt")
PROMPTS = os.path.join(AN, "prompts")
VSR_DIR = os.path.join(ROOT, "超分待验收")
ONE_DIR = os.path.join(ROOT, "一采待验收")
GATE = os.path.join(AN, "_PAUSE_GATE")
OUTDIRS = [r"A:/MiniMaxH3/output/video", r"A:/MiniMaxH3/output"]
API = "http://127.0.0.1:8189"
PY = sys.executable

urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

# 版本标记（产物文件名带版本号 + 完成后写 _done/<段>@<版本>.json）
sys.path.insert(0, AN)
try:
    from version_tag import (is_done, write_marker, find_artifact,
                             artifact_prefix, version_of, version_key)
    _VT_OK = True
except Exception as _e:
    _VT_OK = False
    print("!! version_tag 加载失败：%s" % _e)
    def is_done(s): return False
    def write_marker(s, a, e=None): return None
    def find_artifact(s, d): return None
    def artifact_prefix(s, w, f, k): return None
    def version_of(s): return "v0"
    def version_key(s): return s

# --- 温控参数 ---
HOT_C = 88
HOT_STRIKES = 3
COOL_TO_C = 60
COOL_MIN_S = 60
COOL_MAX_S = 300


def log(msg, **fields):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if fields:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "msg": msg}
        rec.update(fields)
        try:
            with open(JSONL, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass


# ---------- 清单 ----------
def load_tasks():
    if not os.path.exists(TASKS):
        raise SystemExit("找不到任务清单：%s" % TASKS)
    d = json.load(open(TASKS, encoding="utf-8"))
    tasks = d.get("tasks", [])
    for t in tasks:
        t.setdefault("priority", 5)
        t.setdefault("note", "")
        t.setdefault("ref", "720p_full")
    return d.get("batch", "default"), tasks


def load_progress():
    if os.path.exists(PROGRESS):
        try:
            return json.load(open(PROGRESS, encoding="utf-8"))
        except Exception:
            pass
    return {"done": [], "failed": [], "last": None}


def save_progress(p):
    with open(PROGRESS, "w", encoding="utf-8", newline="\n") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)


# ---------- 环境 ----------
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


def comfy_alive():
    return qstate()[0] >= 0


# ---------- 完成判定（同时看 output 和归档）----------
def has_result(t):
    """完成判定（V2.1 改用版本标记，替代文件存在性判断）。

    为什么换掉时间戳判据：
      时间戳只能防「旧产物被误判」，但无法区分「同一段的 v1 产物 vs v2 产物」。
      改用 _done/<段>@<版本>.json：
        - 标记存在 且 提示词 hash 一致 → 该版本已完成
        - 提示词改过（hash 变了）→ 视为新任务，需要重跑
        - 改提示词后版本号通常也会涨（v1→v2），版本键自然不同

    兼容：若 version_tag 不可用，退回旧的产物存在性判断。
    """
    sid = t["id"]
    try:
        if is_done(sid):
            return True
        # 有提示词但未标记 → 未完成
        if prompt_of(sid):
            return False
    except Exception as e:
        log("!! version_tag 调用失败：%s，退回旧判据" % e)
        pass

    # 兜底：旧的产物存在性判断
    deliver = t["deliver"]
    d = os.path.join(VSR_DIR, sid)
    if os.path.isdir(d) and glob.glob(os.path.join(d, "%s_超分_*.mp4" % sid)):
        return True
    for od in OUTDIRS:
        if glob.glob(os.path.join(od, "NCOP_%s_*_%df_1080p_*.mp4" % (sid, deliver))):
            return True
    return False


def prompt_of(sid):
    hs = [f for f in os.listdir(PROMPTS)
          if f.startswith(sid + "_v") and f.endswith(".txt")]
    if not hs:
        return None
    hs.sort(key=lambda x: int(x.split("_v")[1].split(".")[0]))
    return os.path.join(PROMPTS, hs[-1])


def refdir_of(t):
    d = os.path.join(ROOT, "参考视频", t["ref"])
    if not os.path.isdir(d):
        return None
    return t["ref"]


# ---------- 等待/散热 ----------
def wait_idle(max_min, label, need_start=False):
    t0 = time.time()
    started = not need_start
    confirm = stall = hot = 0
    last_report = time.time()
    while True:
        r, p = qstate()
        mem, temp, util = gpu()
        el = int(time.time() - t0)
        if r < 0:
            time.sleep(10)
            continue
        if temp >= HOT_C:
            hot += 1
            log("  ⚠ 温度 %d°C ≥ %d°C（%d/%d）" % (temp, HOT_C, hot, HOT_STRIKES),
                event="hot", label=label, temp=temp)
            if hot >= HOT_STRIKES:
                return "overheat"
        else:
            hot = 0
        if r > 0 or p > 0:
            started, confirm = True, 0
            if util <= 3:
                stall += 1
                if stall >= 30:
                    return "stalled"
            else:
                stall = 0
        elif started:
            confirm += 1
            if confirm >= 3:
                time.sleep(6)
                return True
        if time.time() - last_report >= 3600:
            last_report = time.time()
            log("◇ 小时检查：%s 等待 %d 分｜%d/%d｜%d MiB｜%d°C｜%d%%"
                % (label, el // 60, r, p, mem, temp, util), event="hourly")
            if not comfy_alive():
                return "dead"
        if el > max_min * 60:
            return False
        time.sleep(20)


def cooldown(label):
    """冷却到 60°C 所需时间即等待时间，1–5 分钟，冷却含在等待内。"""
    t0 = time.time()
    while True:
        el = time.time() - t0
        t = gpu()[1]
        if el >= COOL_MIN_S and 0 <= t <= COOL_TO_C:
            log("  散热结束：%d 秒，%d°C" % (int(el), t), event="cooldown", secs=int(el))
            return
        if el >= COOL_MAX_S:
            log("  散热结束：达上限 %d 秒，%d°C" % (COOL_MAX_S, t), event="cooldown", secs=COOL_MAX_S)
            return
        time.sleep(10)


def restart_comfy(reason):
    log("↻ 重启 ComfyUI（%s）" % reason, event="restart")
    r = subprocess.run([PY, os.path.join(AN, "restart_comfy.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = [l for l in (r.stdout or "").splitlines() if l.strip()][-2:]
    log("  rc=%d %s" % (r.returncode, " | ".join(tail)))
    time.sleep(45)


# ---------- 单段 ----------
def run_one(t, progress):
    sid, who, run, deliver = t["id"], t["who"], t["run"], t["deliver"]
    tag = who.replace(",", "")

    log("=== 开始 %s  角色 %s  运行帧 %d  交付帧 %d  参考 %s ==="
        % (sid, who, run, deliver, t["ref"]), event="seg_start", seg=sid)

    p = prompt_of(sid)
    if not p:
        log("!! %s 缺提示词" % sid, event="seg_fail", seg=sid, reason="no_prompt")
        return False
    rd = refdir_of(t)
    if not rd:
        log("!! %s 参考视频目录不存在：%s" % (sid, t["ref"]),
            event="seg_fail", seg=sid, reason="no_refdir")
        return False

    log("  提示词 %s" % os.path.basename(p))

    if qstate() != (0, 0):
        log("  队列非空，先等…")
        if wait_idle(180, "pre-" + sid) is not True:
            log("!! %s 提交前队列未清空" % sid, event="seg_fail", seg=sid)
            return False

    cmd = [PY, os.path.join(AN, "pipeline_seg2.py"), "--seg", sid, "--who", who,
           "--frames", str(run), "--ref-dir", rd, "--one", "--submit"]
    # ★ 产物文件名带版本号：NCOP_A-5_v2_A_39f_1cai
    pfx = artifact_prefix(sid, who, run, "1cai") if _VT_OK else None
    if pfx:
        cmd.extend(["--prefix1", pfx])
        log("  产物前缀 %s" % pfx)
    t_submit = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (r.stdout or "").strip().splitlines()[-2:]
    log("  提交 rc=%d  %s" % (r.returncode, " | ".join(tail)),
        event="submit", seg=sid, rc=r.returncode)
    if r.returncode != 0:
        return False

    t0 = time.time()
    st = wait_idle(180, sid, need_start=True)
    if st == "overheat":
        log("!! %s 过热熔断，中断" % sid, event="overheat", seg=sid)
        try:
            req = urllib.request.Request(API + "/interrupt", data=b"{}",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15)
        except Exception:
            pass
        for _ in range(30):
            if qstate() == (0, 0):
                break
            time.sleep(10)
        return "retry"
    if st == "stalled":
        restart_comfy("%s 卡死" % sid)
        return False
    if st == "dead":
        restart_comfy("ComfyUI 掉线")
        return False
    if st is not True:
        log("!! %s 未确认完成" % sid, event="seg_fail", seg=sid)
        return False

    cost = int(time.time() - t0)
    log("  一采完成：%d 分 %d 秒" % (cost // 60, cost % 60), event="1cai_done", seg=sid, secs=cost)

    src = None
    for od in OUTDIRS:
        # ★ 产物名带版本号：NCOP_<段>_<版本>_<角色>_<帧数>f_1cai
        #   先试带版本的，再退回不带版本的（兼容旧产物）
        pats = []
        if _VT_OK:
            v = version_of(sid) or ""
            pats.append("NCOP_%s_%s_%s_%df_1cai*.mp4" % (sid, v, tag, run))
        pats.append("NCOP_%s_%s_%df_1cai*.mp4" % (sid, tag, run))
        for pat in pats:
            hits = [x for x in glob.glob(os.path.join(od, pat))
                    if os.path.getmtime(x) >= t_submit - 5]
            if hits:
                src = max(hits, key=os.path.getmtime)
                break
        if src:
            break
    if not src:
        log("!! %s 找不到一采产物" % sid, event="seg_fail", seg=sid)
        return False
    in_name = os.path.basename(src)

    if run != deliver:
        tt = time.time()
        rr = subprocess.run([PY, os.path.join(AN, "trim_tail.py"), "--seg", sid,
                             "--in-name", in_name, "--frames", str(deliver)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        lines = [l for l in (rr.stdout or "").splitlines() if l.strip()]
        log("  裁尾 rc=%d  %s" % (rr.returncode, " | ".join(lines[-1:])))
        if rr.returncode != 0:
            return False
        tr = None
        for l in lines:
            if l.startswith("RESULT_OUT="):
                tr = l.split("=", 1)[1].strip()
        if not tr:
            c = os.path.join(AN, "_work", "%s_trim%d.mp4" % (sid, deliver))
            tr = c if os.path.exists(c) else None
        if not tr:
            return False
        in_name = tr

    tsr = time.time()
    rr = subprocess.run([PY, os.path.join(AN, "vsr_pass.py"), "--seg", sid, "--who", who,
                         "--frames", str(deliver), "--in-name", in_name, "--submit"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [l for l in (rr.stdout or "").splitlines() if l.strip()]
    log("  超分提交 rc=%d  %s" % (rr.returncode, " | ".join(lines[-1:])))
    if rr.returncode != 0:
        return False
    if wait_idle(45, sid + "_vsr", need_start=True) is not True:
        return False

    ar = subprocess.run([PY, os.path.join(AN, "archive.py"), "--seg", sid],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    log("  归档 %s" % " | ".join([l for l in (ar.stdout or "").splitlines() if l.strip()][:2]))

    log("=== 完成 %s（一采 %d 分 %d 秒）===" % (sid, cost // 60, cost % 60),
        event="seg_done", seg=sid, secs=cost)
    return True


# ---------- 主流程 ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=None, help="按批次名过滤")
    ap.add_argument("--only", default=None, help="只跑这些段，逗号分隔")
    ap.add_argument("--priority", type=int, default=None, help="只跑该优先级")
    ap.add_argument("--list", action="store_true", help="只列出清单")
    ap.add_argument("--dry", action="store_true", help="只打印将提交内容")
    ap.add_argument("--reset-progress", action="store_true")
    ap.add_argument("--restart-min", type=int, default=240, help="每多少分钟重启 ComfyUI，0=不重启")
    ap.add_argument("--max-min", type=int, default=180, help="单段等待上限")
    a = ap.parse_args()

    if a.reset_progress:
        save_progress({"done": [], "failed": [], "last": None})
        log("进度已清空")

    batch_name, tasks = load_tasks()
    # 原始顺序索引（过滤后仍能保持清单顺序）
    order = {t["id"]: i for i, t in enumerate(tasks)}

    # 过滤
    sel = tasks
    if a.batch:
        sel = [t for t in sel if batch_name == a.batch]
    if a.only:
        want = set(x.strip().upper() for x in a.only.split(","))
        sel = [t for t in sel if t["id"].upper() in want]
    if a.priority is not None:
        sel = [t for t in sel if t["priority"] == a.priority]
    sel.sort(key=lambda t: (t["priority"], order.get(t["id"], 999)))

    prog = load_progress()
    done_set = set(prog.get("done", []))

    print("=" * 78)
    print("批次：%s   选中 %d 段" % (batch_name, len(sel)))
    print("%-6s %-6s %5s %5s %-16s %-4s %-6s %s"
          % ("段", "角色", "运行", "交付", "参考目录", "优先", "状态", "备注"))
    print("-" * 78)
    for t in sel:
        st = "✅已完成" if (t["id"] in done_set or has_result(t)) else "待跑"
        print("%-6s %-6s %5d %5d %-16s %-4d %-6s %s"
              % (t["id"], t["who"], t["run"], t["deliver"], t["ref"],
                 t["priority"], st, t["note"][:24]))
    print("=" * 78)

    if a.list or a.dry:
        if a.dry:
            todo = [t for t in sel if not (t["id"] in done_set or has_result(t))]
            print("\n将按顺序提交 %d 段：%s" % (len(todo), " → ".join(t["id"] for t in todo)))
        return 0

    # 执行
    log("========== 调度启动 批次=%s 共 %d 段 ==========" % (batch_name, len(sel)),
        event="start", batch=batch_name, total=len(sel))
    last_restart = time.time()
    ok_count = 0

    queue = [t for t in sel if not (t["id"] in done_set or has_result(t))]
    i = 0
    while i < len(queue):
        # 闸门
        if os.path.exists(GATE):
            log("⏸ 检测到 _PAUSE_GATE，暂停（等人工移除）", event="gate")
            time.sleep(60)
            continue

        t = queue[i]
        sid = t["id"]

        # 定时重启（0=关闭）
        if a.restart_min > 0 and time.time() - last_restart >= a.restart_min * 60:
            if qstate() == (0, 0):
                restart_comfy("已连续 %d 分钟" % a.restart_min)
                last_restart = time.time()

        res = run_one(t, prog)
        if res is True:
            ok_count += 1
            if sid not in prog["done"]:
                prog["done"].append(sid)
            prog["last"] = sid
            save_progress(prog)
            cooldown(sid)
            i += 1
        elif res == "retry":
            log("↻ %s 过热熔断，保留在队列重试" % sid, event="retry", seg=sid)
            cooldown(sid)
            # 同一段最多重试 2 次
            t["_retries"] = t.get("_retries", 0) + 1
            if t["_retries"] >= 3:
                log("!! %s 熔断重试 3 次，跳过" % sid, event="seg_fail", seg=sid)
                prog["failed"].append(sid)
                save_progress(prog)
                i += 1
        else:
            log("!! %s 失败，跳过" % sid, event="seg_fail", seg=sid)
            prog["failed"].append(sid)
            save_progress(prog)
            cooldown(sid)
            i += 1

    log("========== 结束：成功 %d / %d ==========" % (ok_count, len(queue)),
        event="end", ok=ok_count, total=len(queue))
    return 0


if __name__ == "__main__":
    sys.exit(main())