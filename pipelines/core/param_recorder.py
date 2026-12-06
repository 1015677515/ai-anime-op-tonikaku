# -*- coding: utf-8 -*-
"""参数记录器：每次提交生成任务时，自动把该段的全部参数落盘。

设计目标
--------
**让"复刻某一段"变成可能。** 本项目最大的文档漏洞是：
  68 个提示词文件都在，但「哪版对应哪个 seed / 用了哪张参考图 / 分块多少」全丢了。

本模块提供两个能力：
  1. record()      —— 提交时调用，写入/更新 `参数记录/<段>_参数.md`
  2. finalize()    —— 该段验收通过时调用，冻结到 `定稿/<段>.md`

存储位置
--------
_analysis/参数记录/<段名>_参数.md     完整参数（每段一个文件，累计所有版本）
_analysis/定稿/<段名>.md              最终定稿（验收通过后冻结）

用法
----
    from param_recorder import record, finalize

    # ① 提交时（pipeline_seg2.py 里调用）
    record(seg="S2", version="v4", args=a,
           prompt_file="S2_v4.txt", who="A",
           run_frames=141, deliver_frames=141,
           ref_dir="720p_full", ref_video="S2_141f.mp4",
           ref_images=["A.jpg"],
           artifact=None)

    # ② 完成并验收后
    finalize(seg="S2", version="v4",
             delivered="NCOP_S2_v4_A_141f_1080p_00001_.mp4",
             accepted=True, note="用户：可以")

参数文件格式（Markdown 表格，人可读、可 diff）
-----------------------------------------------
见文件末尾的模板常量。
"""
import hashlib
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
AN = os.path.join(ROOT, "_analysis")
PARAM_DIR = os.path.join(AN, "参数记录")
FINAL_DIR = os.path.join(AN, "定稿")
PROMPTS = os.path.join(AN, "prompts")
JSONL = os.path.join(AN, "_param_log.jsonl")


def _ensure():
    os.makedirs(PARAM_DIR, exist_ok=True)
    os.makedirs(FINAL_DIR, exist_ok=True)


def _prompt_hash(seg, version):
    """提示词内容 hash，用于确认「这次跑的是不是这版提示词」"""
    fn = os.path.join(PROMPTS, "%s_%s.txt" % (seg, version))
    if not os.path.exists(fn):
        return None
    return hashlib.sha256(open(fn, "rb").read()).hexdigest()[:16]


def _prompt_path(seg, version):
    fn = os.path.join(PROMPTS, "%s_%s.txt" % (seg, version))
    return fn if os.path.exists(fn) else None


def _read_section(text, ver):
    """从已有 md 里取某版本的记录块（用于增量更新）"""
    pat = re.compile(r"(### %s\b.*?)(?=\n### |\n## |\Z)" % re.escape(ver), re.S)
    m = pat.search(text)
    return m.group(1) if m else None


TEMPLATE = """# {seg} 参数记录

> **本文件用于复刻。** 每次提交生成任务自动更新。
> 一个版本一个 `###` 块，**不要删旧版本**（对比与追溯要用）。

## 概览

| 项 | 值 |
|---|---|
| 段名 | `{seg}` |
| 角色 | `{who}` |
| 提示词版本 | `{version}` |
| 交付帧 / 运行帧 | {deliver} / {run} |
| 最后更新 | {now} |

---

## 版本记录

"""


def record(seg, version, args=None, prompt_file=None, who=None,
           run_frames=None, deliver_frames=None, ref_dir=None,
           ref_video=None, ref_images=None, artifact=None,
           seed_actual=None, elapsed_sec=None, vram_peak=None, extra=None):
    """写/更新 `参数记录/<段>_参数.md`。

    同一段的同一版本重复调用时，**保留旧的、追加新的一次运行**（用时间戳区分）。
    这样同一版本跑了多次也能追溯。
    """
    _ensure()

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    md_path = os.path.join(PARAM_DIR, "%s_参数.md" % seg)

    # 从 args 里抽参数（args 是 argparse.Namespace 或 dict）
    def g(k, default="—"):
        if args is None:
            return default
        if isinstance(args, dict):
            return args.get(k, default)
        return getattr(args, k, default)

    width, height = g("width"), g("height")
    steps1, lora = g("steps1"), g("lora")
    sampler1, scheduler1 = g("sampler1"), g("scheduler1")
    seed1 = seed_actual if seed_actual is not None else g("seed1")
    head1, ff1, seq1 = g("head1"), g("ff1"), g("seq1")
    upscale = g("upscale")
    crf = g("crf")
    anchor = g("anchor") or "（无）"
    split = g("split")

    ph = _prompt_hash(seg, version)
    pp = _prompt_path(seg, version)

    rv = ref_video or "（未记录）"
    ri = "、".join(ref_images) if ref_images else "（未记录）"

    block = """### {version}

**运行时间**：{now}

| 项 | 值 |
|---|---|
| 提示词文件 | `{pf}` |
| **提示词 hash** | `{ph}` |
| 角色 `--who` | `{who}` |
| **交付帧 / 运行帧** | {deliver} / {run} |
| **分辨率** | {w}×{h} |
| **步数** | {steps1} |
| **LoRA 权重** | {lora}（0 = 不挂 LoRA） |
| sampler / scheduler | `{sampler1}` / `{scheduler1}` |
| **seed（一采）** | **`{seed1}`** |
| **分块 head / ff / seq** | {head1} / {ff1} / {seq1} |
| upscale（二采放大） | {upscale} |
| CRF | {crf} |
| 参考视频目录 | `{refdir}` |
| **参考视频文件** | `{rv}` |
| **参考图（按 <Picture N> 顺序）** | {ri} |
| **锚定帧 `--anchor`** | {anchor} |
| split（二采切分） | {split} |
| 产物 | `{art}` |
| 耗时 | {elapsed} |
| 显存峰值 | {vram} |

""".format(
        version=version, now=now,
        pf=(prompt_file or (os.path.basename(pp) if pp else "（缺失）")),
        ph=(ph or "（文件不存在）"),
        who=(who or "—"),
        deliver=(deliver_frames if deliver_frames is not None else "—"),
        run=(run_frames if run_frames is not None else "—"),
        w=width, h=height, steps1=steps1, lora=lora,
        sampler1=sampler1, scheduler1=scheduler1, seed1=seed1,
        head1=head1, ff1=ff1, seq1=seq1,
        upscale=upscale, crf=crf,
        refdir=(ref_dir or "—"), rv=rv, ri=ri,
        anchor=anchor, split=split,
        art=(artifact or "（尚未产出）"),
        elapsed=("%d 分 %d 秒" % (elapsed_sec // 60, elapsed_sec % 60)
                 if elapsed_sec else "（未记录）"),
        vram=("%d MiB" % vram_peak if vram_peak else "（未记录）"),
    )

    if extra:
        block += "\n**备注**：%s\n\n" % extra

    # 读旧内容或新建
    if os.path.exists(md_path):
        text = open(md_path, encoding="utf-8").read()
    else:
        text = TEMPLATE.format(seg=seg, who=(who or "—"), version=version,
                               deliver=(deliver_frames if deliver_frames is not None else "—"),
                               run=(run_frames if run_frames is not None else "—"),
                               now=now)

    # 更新概览里的「最后更新」
    text = re.sub(r"\| 最后更新 \| .*? \|", "| 最后更新 | %s |" % now, text, count=1)

    # 同版本已存在 → 追加为新的一次运行；否则追加新块
    existing = _read_section(text, version)
    if existing:
        # 同版本重跑：改成 version#2 这样的编号，避免覆盖
        n = 2
        while _read_section(text, "%s#%d" % (version, n)):
            n += 1
        block = block.replace("### %s\n" % version, "### %s#%d\n" % (version, n), 1)
        text = text.rstrip() + "\n\n" + block
    else:
        text = text.rstrip() + "\n\n" + block

    open(md_path, "w", encoding="utf-8", newline="\n").write(text)

    # 同时写 JSONL（便于程序统计）
    rec = {
        "ts": now, "seg": seg, "version": version, "who": who,
        "prompt_file": prompt_file, "prompt_hash": ph,
        "run_frames": run_frames, "deliver_frames": deliver_frames,
        "width": width, "height": height,
        "steps1": steps1, "lora": lora, "sampler1": sampler1,
        "scheduler1": scheduler1, "seed1": seed1,
        "head1": head1, "ff1": ff1, "seq1": seq1,
        "upscale": upscale, "crf": crf,
        "ref_dir": ref_dir, "ref_video": ref_video, "ref_images": ref_images,
        "anchor": anchor, "split": split, "artifact": artifact,
        "elapsed_sec": elapsed_sec, "vram_peak": vram_peak,
    }
    with open(JSONL, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print("  参数已记录 → %s" % os.path.basename(md_path))
    return md_path


def finalize(seg, version, delivered=None, accepted=True, note=None):
    """该段验收通过后，冻结到 `定稿/<段>.md`。

    内容 = 参数记录里该版本的块 + 验收结论 + 交付文件名。
    """
    _ensure()

    md_path = os.path.join(PARAM_DIR, "%s_参数.md" % seg)
    if not os.path.exists(md_path):
        print("  !! 缺参数记录，无法定稿：%s" % md_path)
        return None

    text = open(md_path, encoding="utf-8").read()
    sec = _read_section(text, version)
    if not sec:
        print("  !! 参数记录里找不到版本 %s" % version)
        return None

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    out = """# {seg} 定稿

> **本文件是复刻该镜头的唯一依据。** 验收通过后冻结，不再修改。
> 全部参数来自 `参数记录/{seg}_参数.md` 的 `{version}` 块。

## 验收结论

| 项 | 值 |
|---|---|
| 定稿时间 | {now} |
| **采用版本** | **`{version}`** |
| 是否通过 | {accepted} |
| 交付文件 | `{delivered}` |
| 用户结论 | {note} |

## 完整参数

{sec}
""".format(seg=seg, version=version, now=now,
           accepted=("✅ 通过" if accepted else "❌ 未通过"),
           delivered=(delivered or "（未填写）"),
           note=(note or "（未记录）"),
           sec=sec.strip())

    p = os.path.join(FINAL_DIR, "%s.md" % seg)
    open(p, "w", encoding="utf-8", newline="\n").write(out)
    print("  定稿已冻结 → %s" % os.path.basename(p))
    return p


def list_recorded():
    """列出已记录参数的段（供巡检）"""
    _ensure()
    files = [f for f in os.listdir(PARAM_DIR) if f.endswith("_参数.md")]
    print("已记录参数的段：%d 个" % len(files))
    for f in sorted(files):
        p = os.path.join(PARAM_DIR, f)
        n = len(re.findall(r"^### ", open(p, encoding="utf-8").read(), re.M))
        print("  %-22s %d 个版本  %6d B" % (f, n, os.path.getsize(p)))
    finals = [f for f in os.listdir(FINAL_DIR) if f.endswith(".md") and f != "README.md"]
    print("已定稿的段：%d 个" % len(finals))
    for f in sorted(finals):
        print("  %s" % f)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        list_recorded()
    else:
        print(__doc__)
