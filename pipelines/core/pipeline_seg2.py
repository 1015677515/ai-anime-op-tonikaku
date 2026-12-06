#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一采 + 二采 单条工作流（latent 直传，零 VAE 往返）

结构（对齐 生成视频测试-恋爱循环/_analysis/自用动漫换人物工作流.json）：

  一采 #9 MiniMaxH3ReferenceToVideo → #14 SamplerCustomAdvanced (out0 = AV latent)
      ├─ 旁路：#15 VAEDecode → #17 CreateVideo → #18 SaveVideo（一采 mp4，验收看这个）
      └─ 直传：#406 LTXVSeparateAVLatent
                 video_latent → #407 MinimaxH3LatentUpscaler3D → #408 Concat
                 audio_latent ─────────────────────────────→ #408 Concat
                    → #50 MMH3SplitUpscale → #70 VAEDecode
                    → #71 CreateVideo → #72 SaveVideo（二采 mp4，1536x864）

★ 二采不读 mp4，latent 全程在内存里流转。
★ 超分不在本图内（141 帧 2x 必 OOM），由 vsr_pass.py 在 mp4 上分批做。

用法:
    python pipeline_seg2.py --seg S2 --who A --frames 141 --one     # 只跑一采
    python pipeline_seg2.py --seg S2 --who A --frames 141 --all     # 一采+二采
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

VAE_V = "minimax_h3_video_vae_fp16.safetensors"
VAE_A = "minimax_h3_audio_vae_fp32.safetensors"
UNET = "minimax_h3_ref2va_pruned_w6a8.safetensors"
LORA_8 = "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors"
CLIP = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
UP3D = "minimax_h3_latent_upscaler_3d_fp16.safetensors"

SIG_2CAI_8 = "0.7, 0.64, 0.55, 0.43, 0.3, 0.17, 0.08, 0.02, 0.0"
SIG_2CAI_4 = "0.5, 0.35, 0.17, 0.04, 0.0"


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


def ensure_input(src, name):
    dst = os.path.join(INPUT, name)
    if not (os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src)):
        shutil.copy2(src, dst)
        print("  复制到 input: %s (%d B)" % (name, os.path.getsize(dst)))
    return name


def build(a, prompt1, prompt2, img_names, ref_name):
    """img_names: 角色参考图在 input/ 下的文件名列表，顺序 = --who 的顺序。
    多人换人挂 ref_images.ref_image_0/1/2…（节点是 COMFY_AUTOGROW_V3，可自动增长）。"""
    sig2 = a.sig2 or (SIG_2CAI_4 if a.steps2 <= 5 else SIG_2CAI_8)
    up_w = int(a.width * a.upscale) // 32 * 32
    up_h = int(a.height * a.upscale) // 32 * 32
    a._up = (up_w, up_h)
    a._sig2 = sig2

    # 8 步必须挂 8step LoRA；20 步挂 LoRA 会过采样（手册 §3.2），所以按步数自动决定
    use_lora = a.lora > 0 and a.steps1 <= 8
    model_src = ["2", 0] if use_lora else ["1", 0]

    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        "3": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": CLIP, "type": "minimax", "device": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": VAE_V}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": VAE_A}},
        # ---- 一采 ----
        "6": {"class_type": "LoadImage", "inputs": {"image": img_names[0]}},
        "7": {"class_type": "LoadVideo", "inputs": {"file": ref_name}},
        "8": {"class_type": "GetVideoComponents", "inputs": {"video": ["7", 0]}},
        "30": {"class_type": "MiniMaxLowVRAMAttention",
               "inputs": {"model": model_src, "head_chunks": a.head1}},
        "31": {"class_type": "MiniMaxChunkFeedForward",
               "inputs": {"model": ["30", 0], "chunks": a.ff1, "seq_threshold": a.seq1}},
        "9": {"class_type": "MiniMaxH3ReferenceToVideo",
              "inputs": {"clip": ["3", 0], "prompt": prompt1,
                         "width": a.width, "height": a.height, "length": a.frames,
                         "ref_image_size": "match",
                         "vae": ["4", 0], "audio_vae": ["5", 0],
                         "ref_images.ref_image_0": ["6", 0],
                         "ref_videos.ref_video_0": ["8", 0]}},
        "10": {"class_type": "RandomNoise", "inputs": {"noise_seed": a.seed1}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": ["31", 0], "conditioning": ["9", 0]}},
        "12": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": a.sampler1}},
        "13": {"class_type": "BasicScheduler",
               "inputs": {"model": ["1", 0], "scheduler": a.scheduler1,
                          "steps": a.steps1, "denoise": 1.0}},
        "14": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["10", 0], "guider": ["11", 0], "sampler": ["12", 0],
                          "sigmas": ["13", 0], "latent_image": ["9", 1]}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["4", 0]}},
        "16": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["14", 0], "vae": ["5", 0]}},
        "17": {"class_type": "CreateVideo",
               "inputs": {"images": ["15", 0], "audio": ["16", 0], "fps": 24.0}},
        "18": {"class_type": "SaveVideo",
               "inputs": {"video": ["17", 0], "filename_prefix": a.prefix1, "format": "auto"}},

        # ---- 二采：latent 直传 ----
        "406": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["14", 0]}},
        "407": {"class_type": "MinimaxH3LatentUpscaler3D",
                "inputs": {"latent": ["406", 0], "model_name": UP3D,
                           "mode": "scale by multiplier", "mode.scale": a.upscale,
                           "align": 32, "enable_temporal_chunking": True,
                           "force_unload": False, "device": "cuda", "precision": "fp16"}},
        "408": {"class_type": "LTXVConcatAVLatent",
                "inputs": {"video_latent": ["407", 0], "audio_latent": ["406", 1]}},
        "20": {"class_type": "MiniMaxLowVRAMAttention",
               "inputs": {"model": model_src, "head_chunks": a.head2}},
        "21": {"class_type": "MiniMaxChunkFeedForward",
               "inputs": {"model": ["20", 0], "chunks": a.ff2, "seq_threshold": a.seq2}},
        "22": {"class_type": "MiniMaxH3ReferenceToVideo",
               "inputs": {"clip": ["3", 0], "prompt": prompt2,
                          "width": up_w, "height": up_h, "length": a.frames,
                          "ref_image_size": "match",
                          "vae": ["4", 0], "audio_vae": ["5", 0],
                          "ref_images.ref_image_0": ["6", 0]}},
        "40": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "41": {"class_type": "RandomNoise", "inputs": {"noise_seed": a.seed2}},
        "42": {"class_type": "ManualSigmas", "inputs": {"sigmas": sig2}},
        "60": {"class_type": "MMH3TemporalSplitParamsV10",
               "inputs": {"chunk_frames": a.split, "temporal_overlap_frames": 22,
                          "anchor_strength": 0.0, "motion_anchor_frames": "22",
                          "identity_anchor_frames": 24}},
        "61": {"class_type": "MMH3SpatialSplitParamsV10",
               "inputs": {"tile_width": a.tile, "tile_height": a.tile,
                          "overlap_ratio": 0.25, "fade_ratio": 0.5,
                          "min_tile_size": 256, "seam_denoise": a.seam_denoise}},
        "50": {"class_type": "MMH3SplitUpscale",
               "inputs": {"model": ["21", 0], "conditioning": ["22", 0],
                          "latent": ["408", 0], "noise": ["41", 0],
                          "sampler": ["40", 0], "sigmas": ["42", 0],
                          "cfg": 1.0, "seam_polish": a.seam_polish, "color_match": True,
                          "temporal_split_param": ["60", 0],
                          "spatial_split_param": ["61", 0]}},
        "70": {"class_type": "VAEDecode", "inputs": {"samples": ["50", 0], "vae": ["4", 0]}},
        "71": {"class_type": "CreateVideo", "inputs": {"images": ["70", 0], "fps": 24.0}},
        "72": {"class_type": "SaveVideo",
               "inputs": {"video": ["71", 0], "filename_prefix": a.prefix2,
                          "format": "mp4", "codec": "h264", "crf": a.crf}},
    }

    # ---- 多人换人：第 2 张起挂 ref_image_1 / ref_image_2 … ----
    for i, nm in enumerate(img_names[1:], start=1):
        nid = "6_%d" % i
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": nm}}
        wf["9"]["inputs"]["ref_images.ref_image_%d" % i] = [nid, 0]
        if not a.no_upscale:
            wf["22"]["inputs"]["ref_images.ref_image_%d" % i] = [nid, 0]

    # 8 步才接 LoRA（20 步挂 LoRA 会过采样，手册 §3.2）
    if use_lora:
        wf["2"] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": ["1", 0], "lora_name": LORA_8,
                              "strength_model": a.lora}}

    # --no-upscale：二采取消 3D 放大，latent 直接合音轨后重绘（720p 一采用）
    if a.no_upscale:
        wf["408"]["inputs"]["video_latent"] = ["406", 0]
        wf.pop("407", None)
        a._up = (a.width, a.height)
        wf["22"]["inputs"]["width"] = a.width
        wf["22"]["inputs"]["height"] = a.height
    return wf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", required=True)
    ap.add_argument("--who", default="A")
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--width", type=int, default=1344)
    ap.add_argument("--height", type=int, default=768)
    ap.add_argument("--steps1", type=int, default=8,
                    help="一采步数。默认 8（配合 8step LoRA，速度快）；追求画质时手动传 20（此时自动不挂 LoRA）")
    ap.add_argument("--lora", type=float, default=1.0,
                    help="8step LoRA 强度。默认 1.0；steps1>8 时自动不接（20 步挂 LoRA 会过采样）")
    ap.add_argument("--head1", type=int, default=2)
    ap.add_argument("--ff1", type=int, default=2)
    ap.add_argument("--seq1", type=int, default=4096)
    ap.add_argument("--sampler1", default="res_multistep")
    ap.add_argument("--scheduler1", default="simple")
    ap.add_argument("--seed1", type=int, default=0)
    ap.add_argument("--steps2", type=int, default=4)
    ap.add_argument("--sig2", default=None)
    ap.add_argument("--head2", type=int, default=2)
    ap.add_argument("--ff2", type=int, default=2)
    ap.add_argument("--seq2", type=int, default=4096)
    ap.add_argument("--seed2", type=int, default=43)
    ap.add_argument("--upscale", type=float, default=1.5)
    ap.add_argument("--no-upscale", action="store_true",
                    help="二采取消 3D 放大，直接按一采分辨率重绘（720p 一采用）")
    ap.add_argument("--ref-dir", default="720p_full",
                    help="参考视频子目录：720p_full（全取版）/ 720p_alt（交替区）/ 720p_<seg>_73帧（抽帧版）")
    ap.add_argument("--anchor", default=None,
                    help="首帧锚定图名（不含扩展名），作为最后一张参考图挂载")
    ap.add_argument("--split", type=int, default=107)
    ap.add_argument("--tile", type=int, default=1024)
    ap.add_argument("--seam-denoise", type=float, default=1.0)
    ap.add_argument("--seam-polish", default="off")
    ap.add_argument("--crf", type=float, default=16.0)
    ap.add_argument("--prefix1", default=None)
    ap.add_argument("--prefix2", default=None)
    ap.add_argument("--one", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--submit", action="store_true")
    a = ap.parse_args()

    # --who 支持 "A" / "A,B" / "AB" / "CDE"（段表里多角色是不带逗号的，必须拆成单字母）
    # 前缀里的角色段合并成 AB / CDE —— archive.py 的正则只认 [A-Z]+，不能带逗号
    raw = a.who.replace("+", ",").replace("/", ",").replace(" ", ",")
    whos = [x.strip().upper() for x in raw.split(",") if x.strip()]
    # "AB" / "CDE" 这种紧凑写法要按单字母拆开（本项目角色只有 A–I 单字母）
    expanded = []
    for w in whos:
        if len(w) > 1 and w.isalpha():
            expanded.extend(list(w))
        else:
            expanded.append(w)
    whos = list(dict.fromkeys(expanded))   # 去重保序
    who_tag = "".join(whos)
    a.who = ",".join(whos)
    a.prefix1 = a.prefix1 or "video/NCOP_%s_%s_%df_1cai" % (a.seg, who_tag, a.frames)
    a.prefix2 = a.prefix2 or "video/NCOP_%s_%s_%df_2cai" % (a.seg, who_tag, a.frames)

    pdir = os.path.join(ROOT, "_analysis", "prompts")
    cands = sorted([f for f in os.listdir(pdir) if f.startswith(a.seg + "_v") and f.endswith(".txt")],
                   key=lambda x: int(x.split("_v")[1].split(".")[0]))
    p1 = open(os.path.join(pdir, cands[-1]), encoding="utf-8").read().strip()
    p2f = os.path.join(pdir, "%s_2cai.txt" % a.seg)
    p2 = open(p2f, encoding="utf-8").read().strip() if os.path.exists(p2f) else p1

    # ---- 参考图：每个角色一张，顺序 = --who 的顺序 = 提示词 <Picture N> 的顺序 ----
    img_names = []
    for w in whos:
        refp = None
        for ext in (".jpg", ".png"):
            q = os.path.join(ROOT, "参考图与参考素材", w + ext)
            if os.path.exists(q):
                refp = q
                break
        if not refp:
            print("!! 角色 %s 参考图缺失（参考图与参考素材/%s.jpg|png）" % (w, w))
            return 3
        img_names.append(ensure_input(refp, "ncop_%s_ref%s" % (w, os.path.splitext(refp)[1].lower())))

    # ---- 可选：首帧锚定图，作为最后一张参考图（--anchor NAME）----
    # 用途：把「第一帧应该长什么样」直接喂给模型（如 S14test 的无卡片首帧）
    if getattr(a, "anchor", None):
        ap_ = None
        for ext in (".jpg", ".png"):
            q = os.path.join(ROOT, "参考图与参考素材", a.anchor + ext)
            if os.path.exists(q):
                ap_ = q
                break
        if not ap_:
            print("!! 锚定图缺失：参考图与参考素材/%s.jpg|png" % a.anchor)
            return 3
        img_names.append(ensure_input(
            ap_, "ncop_anchor_%s%s" % (a.anchor, os.path.splitext(ap_)[1].lower())))
        print("  锚定图       %s（作为 <Picture %d>）" % (a.anchor, len(img_names)))
    refdir = os.path.join(ROOT, "参考视频", a.ref_dir)
    rv = [f for f in os.listdir(refdir)
          if f.startswith(a.seg + "_") and f.endswith(".mp4")]
    if not rv:
        print("!! 参考视频缺失：%s/ 下找不到 %s_*.mp4" % (a.ref_dir, a.seg))
        return 3
    rv.sort()
    ref_name = ensure_input(os.path.join(refdir, rv[0]), "ncop_%s.mp4" % a.seg)
    print("  参考视频     %s/%s" % (a.ref_dir, rv[0]))

    wf = build(a, p1, p2, img_names, ref_name)
    up_w, up_h = a._up
    n_time = -(-a.frames // a.split)
    n_cols = -(-up_w // a.tile)
    n_rows = -(-up_h // a.tile)

    print("=== 一采 + 二采（latent 直传）===")
    print("  段 / 角色    %s / %s   %d 帧   参考图 %d 张" % (a.seg, who_tag, a.frames, len(img_names)))
    _use_lora = a.lora > 0 and a.steps1 <= 8
    _lora_state = ("LoRA %.2f（已挂）" % a.lora) if _use_lora else (
        "无 LoRA" + ("（--lora %.2f 被忽略：>8 步会过采样）" % a.lora if a.lora > 0 else ""))
    print("  一采         %dx%d  %d 步  %s/%s  seed %d  chunks %d/%d  %s"
          % (a.width, a.height, a.steps1, a.sampler1, a.scheduler1, a.seed1, a.head1, a.ff1,
             _lora_state))
    if a.no_upscale:
        print("  ── 直传 ──   #14.out0 → #406 拆AV → #408 合AV（★ 跳过3D放大）→ #50")
    else:
        print("  ── 直传 ──   #14.out0 → #406 拆AV → #407 3D放大 %.4f× → #408 合AV → #50"
              % a.upscale)
    print("  二采         %dx%d  %d 步  sigma %s  seed %d" % (up_w, up_h, a.steps2, a._sig2, a.seed2))
    print("               时间 split=%d → %d 块 × 空间 tile=%d(%dx%d) → 共 %d 块"
          % (a.split, n_time, a.tile, n_cols, n_rows, n_time * n_cols * n_rows))
    print("               anchor 0.0 / color_match True / seam_polish %s / seam_denoise %.2f"
          % (a.seam_polish, a.seam_denoise))
    print("  超分         不在本图内 → 由 vsr_pass.py 在 mp4 上分批（手册 #446 方案 C）")
    print("  参考图       %s" % " / ".join(img_names))
    print("  参考视频     %s" % ref_name)
    print("  提示词       一采 %s（%d 字）/ 二采 %s（%d 字）"
          % (cands[-1], len(p1), os.path.basename(p2f) if os.path.exists(p2f) else "共用一采", len(p2)))
    print("  输出         %s / %s" % (a.prefix1, a.prefix2))

    if a.one:
        wf.pop("72")
        print("\n  模式：只跑一采（已移除二采 SaveVideo）")

    if a.json_only:
        print("节点       %s" % " ".join(sorted(wf.keys())))
        print("一采 ref 槽 %s" % [k for k in wf["9"]["inputs"] if k.startswith("ref_")])
        if "22" in wf:
            print("二采 ref 槽 %s" % [k for k in wf["22"]["inputs"] if k.startswith("ref_")])
        print(json.dumps(wf, ensure_ascii=False, indent=1)[:7000])
        return 0
    if not a.submit:
        print("\n（未加 --submit，未提交）")
        return 0

    q = get("/queue")
    if len(q.get("queue_running", [])) + len(q.get("queue_pending", [])):
        print("!! 队列非空")
        return 4
    try:
        res = post("/prompt", {"prompt": wf, "client_id": "ncop_pipe_%s" % a.seg})
    except urllib.error.HTTPError as e:
        print("!! HTTP %s: %s" % (e.code, e.read().decode("utf-8")[:2500]))
        return 5
    if res.get("node_errors"):
        print("!! 节点错误:\n%s" % json.dumps(res["node_errors"], ensure_ascii=False, indent=1)[:3000])
        return 6
    print("\n  已提交 %s   prompt_id=%s" % (time.strftime("%H:%M:%S"), res.get("prompt_id")))

    # ★ 自动记录参数（用于复刻）。失败不影响提交。
    try:
        from param_recorder import record as _record_param
        # 提示词版本：从 cands[-1] 的文件名解析（如 S2_v4.txt → v4）
        _pf = cands[-1] if cands else None
        _ver = "v0"
        if _pf:
            import re as _re
            _m = _re.search(r"_v(\d+)\.txt$", _pf)
            if _m:
                _ver = "v" + _m.group(1)
        _record_param(
            seg=a.seg, version=_ver, args=a, prompt_file=_pf, who=who_tag,
            run_frames=a.frames, deliver_frames=a.frames,
            ref_dir=a.ref_dir, ref_video=(rv[0] if rv else None),
            ref_images=img_names, artifact=a.prefix1,
            extra=("只跑一采（--one）" if a.one else None),
        )
    except Exception as _e:
        print("  !! 参数记录失败（不影响生成）：%s" % _e)

    return 0


if __name__ == "__main__":
    sys.exit(main())