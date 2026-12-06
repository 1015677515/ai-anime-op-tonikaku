# pipelines · 代码说明

实际跑通整片的研究代码，按功能分五类。**没有整理成通用工具，但每个环节都能对照着读。**

## core/ · 生成与归档

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| `pipeline_seg2.py` | 一采 + 二采提交（含自动参数记录） | `--seg` `--who` `--frames` `--steps1` `--lora` `--head1` `--ff1` `--seq1` `--one` `--submit` |
| `vsr_pass.py` | RTX VSR 超分提交 | `--vsr-scale` `--quality` `--strength` `--out-w` `--out-h` |
| `trim_tail.py` | 裁尾到交付帧数 | `--frames` |
| `archive.py` | 归档到 超分待验收/<段>/ | — |
| `version_tag.py` | 版本键 + 提示词 hash 判定 | `--seg` `--mark` `--unmark` `--list` |
| `param_recorder.py` | **参数自动落盘**（复刻用） | `record()` / `finalize()` / `--list` |

## batch/ · 批处理

| 脚本 | 用途 |
|---|---|
| `run_batch_v2.py` | 夜跑调度器（三层温控 / 卡死自愈 / 断点续跑） |
| `launch_comfy.py` | 启动 ComfyUI（DETACHED_PROCESS，脱离终端） |
| `restart_comfy.py` | 重启 ComfyUI |

**命令行**：

```bash
python run_batch_v2.py --batch <批次名>       # 按批次跑
python run_batch_v2.py --only A-5,B-1,S4     # 只跑指定段
python run_batch_v2.py --dry                 # 只打印将提交什么
python run_batch_v2.py --priority 1          # 只跑重跑段
```

## assemble/ · 拼接与校验

| 脚本 | 用途 | 注意 |
|---|---|---|
| `build_final_impl.py` | 成片拼接 | **含 `setpts=N/24/TB` 修复，不可省** |
| `audit_segments.py` | 静帧检测 | 判据 MAD<0.02 占比>30% |
| `audit_seg_source.py` | 来源核查 | 逐帧指纹 MAD<1.5 同源 |

## subtitle/ · 字幕

| 脚本 | 用途 |
|---|---|
| `forced_align4.py` | Whisper 强制对齐（`vad_filter=False` 关键） |
| `make_srt_final_b.py` | SRT 多编码生成（UTF-8 BOM / GBK） |
| `find_audio_offset.py` | 全局音频偏移（互相关） |
| `measure_offset_segments.py` | **分段偏移测量（能发现速度差）** |

## tools/ · 工具

| 脚本 | 用途 |
|---|---|
| `compare_versions.py` | 多版本清晰度量化对比（Laplacian / Tenengrad / 高频） |
| `test_1088_vsr.py` | 三链路超分实测 |
| `make_contact_sheets.py` | 批量联系表 |

## 环境要求

| 项 | 版本/路径 |
|---|---|
| 系统 | Windows |
| Python | 3.12 |
| ffmpeg | 需含 libplacebo（支持 RTX VSR） |
| ComfyUI | 端口 8189 |
| 模型 | 见 `docs/02-人物替换.md` |

## 路径配置

每个脚本顶部都写了 `ROOT` 常量（本项目为 `<PROJECT_ROOT>`），
**复用时需改成你自己的项目路径。**

```python
ROOT = r"<PROJECT_ROOT>"
AN = os.path.join(ROOT, "_analysis")
```
