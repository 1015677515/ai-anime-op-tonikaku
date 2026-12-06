# workflows · ComfyUI 工作流

| 文件 | 节点数 | 用途 |
|---|---|---|
| `h3_ref2va_video_edit.json` | 20 | **一采**：H3 Ref2VA 视频编辑（含可选 8 步 LoRA） |
| `h3_ref2va_2cai.json` | 32 | **二采**：latent 零往返 + 3D 放大 + 分块重绘 |
| `vsr_upscale.json` | — | 超分说明（**非 ComfyUI 节点**，走 ffmpeg + RTX VSR） |

## 一采工作流（h3_ref2va_video_edit.json）

**节点链路**：

```
UNETLoader(1) ──→ [LoraLoaderModelOnly(2)] ──→ LowVRAMAttention(30) ──→ ChunkFeedForward(31)
                                                                          ↓
CLIPLoader(3) ────────────────────────────────────────────────────→ Ref2Video(9)
VAELoader_video(4) ─→ Ref2Video(9).vae                                    ↓
VAELoader_audio(5) ─→ Ref2Video(9).audio_vae                        BasicGuider(11) ──→ BasicScheduler(13)
LoadImage(6) ───────→ Ref2Video(9).ref_image_0                            ↓
LoadVideo(7) → GetVideoComponents(8) → Ref2Video(9).ref_video_0     SamplerCustomAdvanced(14)
                                                                          ↓
RandomNoise(10) ─┐                                          VAEDecode(15) + VAEDecodeAudio(16)
KSamplerSelect(12)┼──────────────────────────────────────────────────────┘
                                                                          ↓
                                                   CreateVideo(17, fps=24) → SaveVideo(18)
```

**关键点**：

| 项 | 说明 |
|---|---|
| **LoRA 自动互斥** | `use_lora = lora > 0 and steps1 <= 8`；20 步时自动不挂 |
| **分块** | `head_chunks` / `chunks` / `seq_threshold` 按分辨率和帧数选 |
| **参考图** | `ref_images.ref_image_0`（可扩展 `ref_image_1`、`ref_image_2`） |
| **参考视频** | `ref_videos.ref_video_0` |
| **fps** | 24.0（本项目统一 24fps） |

## 二采工作流（h3_ref2va_2cai.json）

**核心：latent 零往返**（一采 latent 直接进二采，不落盘不读盘）。

```
SamplerCustomAdvanced(14).out0  ← 一采结果 latent
        ↓
LTXVSeparateAVLatent(406)      拆视频/音频 latent
        ↓
MinimaxH3LatentUpscaler3D(407, scale 1.5)   3D 放大
        ↓
LTXVConcatAVLatent(408)        合回 AV latent
        ↓
LowVRAMAttention(20) → ChunkFeedForward(21) → Ref2Video(22)
        ↓
MMH3TemporalSplitParams(60) + MMH3SpatialSplitParams(61)
        ↓
MMH3SplitUpscale(50)           分块重绘
        ↓
VAEDecode(70) → CreateVideo(71, fps=24) → SaveVideo(72)
```

**关键参数**：

| 参数 | 值 | 说明 |
|---|---|---|
| `anchor_strength` | **0.0** | 默认 0.999 会每步锁回锚点，模型不重绘 |
| `color_match` | **True** | 修同一镜头内部的背景色差 |
| `seam_polish` | **off** | 最大提速点；只有肉眼看到接缝才改 `auto` |
| `mode.scale`（3D 放大） | 1.5 | 一采 1344×768 → 二采 2016×1152 |
| `split`（时间块） | 107 | 每块 107 帧 |
| `tile`（空间块） | 1024 | 每块 1024×1024 |

**本项目实际用法**：为了控制显存与时间，**所有段只跑一采**（`--one`），跳过二采。

## 超分（vsr_upscale.json）

**这个不是 ComfyUI 工作流**，而是超分参数的说明性 JSON。

本项目超分走 **ffmpeg + libplacebo + NVIDIA RTX VSR**：

```bash
ffmpeg -i <输入.mp4> \
  -vf "scale=1920:1088:flags=lanczos,libplacebo=w=1920:h=1088:upscaler=nvidia_rtx_vsr:nvidia_rtx_vsr_strength=1.0" \
  -c:v libx264 -crf 16 -pix_fmt yuv420p -movflags +faststart <输出.mp4>
```

JSON 里记录了：

- 完整调用参数（scale / quality / strength / encoding / CRF / fps）
- **三链路实测对比数据**（A / B / C，四段 × Laplacian/Tenengrad/高频）

详见 `docs/04-超分.md`。

## 复现说明

**这些 JSON 是 API 格式**（可直接 `POST /prompt` 提交），不是 ComfyUI 的 UI 格式。

**如果要在 ComfyUI 界面里打开**：

1. 用 `pipeline_seg2.py --json-only` 打印实际提交的 JSON
2. 或参考本目录的节点连线，在界面里手动重建

**★ 模型文件名必须与本地一致**（见 `docs/02-人物替换.md` 的模型表），
否则会报 `Value not in list`。
