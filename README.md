# AI 动漫 OP 重制 · 《总之就是非常可爱》NCOP 人物替换

把《总之就是非常可爱》的无字幕 OP（NCOP，90 秒）整支重做：原片里的角色全部换成自定义角色，
保留原曲、剪辑节奏和分镜。成片 **2158 帧 / 1920×1088 / 24fps / 89.92 秒**。

这个仓库公开的是**做法**：35 个镜头的分镜表、每个镜头最终通过的提示词、
一套 6300 行的通用技术手册、完整的池水线代码与 ComfyUI 工作流，
以及一整条从分镜到字幕的踩坑记录。**不包含**任何原作画面、生成视频或音乐。

## 成品预览

| | |
|---|---|
| ![](images/preview-01-s2-starry.png)<br>**S2 · 星空下的鲸鱼女仆** | ![](images/preview-02-s9-closeup.png)<br>**S9 · 面部特写** |
| ![](images/preview-03-b4-pink-card.png)<br>**B-4 · 卡片分屏（粉卡 + 人物）** | ![](images/preview-04-s14-dragons.png)<br>**S14 · 双龙红蓝交替** |
| ![](images/preview-05-s19-title.png)<br>**S19 · 标题动画** | ![](images/preview-06-s24-arch.png)<br>**S24 · 结尾花拱** |

`成品样帧/` 里另有 **30 张**不同镜头的成片原帧（1920×1088 PNG 无损），完整清单见 `成品样帧/index.csv`。

## 项目数字

| 项 | 值 |
|---|---|
| 原片 | 1920×1080 / 24000÷1001 fps / 2808 帧 |
| 成片 | **1920×1088 / 24 fps / 2158 帧 / 89.92 秒** |
| 镜头单元 | **35 个**（31 段生成 + 4 段直通） |
| 提示词 | 40 段最终版（含 15 段的迭代历史） |
| 硬件 | 单张 RTX 3070 Ti Laptop（8 GB）+ Ryzen 7 6800H |
| 生成参数 | 1344×768 或 1920×1088 / 8 步 + LoRA 1.0 |
| 超分 | RTX VSR ×2 / ULTRA / strength 1.0 |

## 流程

| 步骤 | 做什么 | 文档 |
|---|---|---|
| 1. 分镜切分 | 按原片剪辑点切成 35 个单元，定下每段角色与处理方式 | [docs/01-分镜切分.md](docs/01-分镜切分.md) |
| 2. 逐镜人物替换 | 本地 MiniMax H3 视频编辑：原镜头 + 角色人设图 → 换人新镜头；逐镜验收，不行改提示词重跑 | [docs/02-人物替换.md](docs/02-人物替换.md) |
| 3. 拼接 | 每段取最终通过版，按原时间轴拼回，铺原音轨 | [docs/03-拼接.md](docs/03-拼接.md) |
| 4. 超分 | 1344×768 或 1088p → 1920×1088；实测三条链路对比 | [docs/04-超分.md](docs/04-超分.md) |
| 5. 字幕 | 36 句中日双语，三种时间轴来源 + 分段音频偏移测量 | [docs/05-字幕.md](docs/05-字幕.md) |
| 6. 批处理 | 无人值守夜跑，三层温控 + 卡死自愈 | [docs/06-批处理与温控.md](docs/06-批处理与温控.md) |

流程图（Mermaid）：[docs/流程图.md](docs/流程图.md)

## 目录

```
handbook/          通用技术手册（6300 行 / 18 章，本项目最大的沉淀）
project/           本项目资料
  ├─ 完工日志.md        交付清单、技术路线、硬约束
  ├─ 记录日志.md        全部实测数据（1200+ 行）
  ├─ 验收记录.md        逐段的采用/弃用判断与用户原话
  ├─ 镜头表.md          35 个镜头的权威帧区间表
  ├─ 段表.md            生成参数表
  ├─ 调度器V2说明.md     调度器 9 章完整文档
  └─ prompts/          40 个最终通过的 H3 提示词
data/              索引与配置
  ├─ prompts_index.csv  版本 / 帧数 / 角色 / 原片区间
  ├─ tasks.json         夜跑任务清单
  ├─ sub_timeline_final.json  字幕最终时间轴
  └─ audio_offset.json  音频偏移测量结果
cast/              角色人设
  ├─ README.md          9 个角色的外观与出场段
  └─ designs/           A–I 人设图
pipelines/         全部代码（core / batch / assemble / subtitle / tools）
workflows/         ComfyUI 工作流（一采 / 二采 / 超分说明）
docs/              六篇步骤文档 + 流程图
成品样帧/           30 张成片原帧 + index.csv
```

## 代码说明

`pipelines/` 是实际跑通整片的研究代码，每个环节都能对照着读：

**core/**（生成与归档）
- `pipeline_seg2.py`：一采 + 二采提交（含自动参数记录）
- `vsr_pass.py`：RTX VSR 超分提交
- `trim_tail.py`：裁尾到交付帧数
- `archive.py`：归档到待验收目录
- `version_tag.py`：版本键 + 提示词 hash 判定
- `param_recorder.py`：**参数自动落盘**（复刻用）

**batch/**（批处理）
- `run_batch_v2.py`：夜跑调度器（三层温控 / 卡死自愈 / 断点续跑）
- `launch_comfy.py` / `restart_comfy.py`：ComfyUI 启动与重启（DETACHED_PROCESS）

**assemble/**（拼接与校验）
- `build_final_impl.py`：成片拼接（含 `setpts` 修复）
- `audit_segments.py`：静帧检测
- `audit_seg_source.py`：来源核查（逐帧指纹比对）

**subtitle/**（字幕）
- `forced_align4.py`：Whisper 强制对齐
- `make_srt_final_b.py`：SRT 多编码生成
- `find_audio_offset.py`：全局音频偏移（互相关）
- `measure_offset_segments.py`：**分段偏移测量**（能发现速度差）

**tools/**（工具）
- `compare_versions.py`：多版本清晰度量化对比
- `test_1088_vsr.py`：三链路超分实测
- `make_contact_sheets.py`：批量联系表

运行需要：Windows、Python 3.12、ffmpeg（含 libplacebo 以支持 RTX VSR）、
ComfyUI + MiniMax H3 模型（`minimax_h3_ref2va` / `qwen3vl_32b` CLIP / 两个 VAE / 8 步 LoRA / 3D 放大）。
代码默认的项目根目录写在各自脚本顶部，需按你的路径修改。

## 提示词写法

本地 ComfyUI 没有官方的提示词改写器，必须严格按 MiniMax 官方 Ref2VA 六段格式写，
随手写的短提示词会直接照抄原片。

六段依次是：

1. `subject_definitions`：定义 `<Video 1>` 和每个 `<Subject N>`
2. `summary`：以 `[video editing + reference generation]` 开头，一句话说清换了谁
3. `retention_analysis`：每个元素保留多少（`fully_preserved` / `partially_preserved`）
4. `detailed_description`：风格 + 构图 + 相机 + 时长 + 分段动作轴
5. `overall_soundscape`：`N/A`
6. `non_diegetic_music`：`N/A`

完整实例：[project/prompts/S2_v4.txt](project/prompts/S2_v4.txt)。
详细经验（含 STAGE 分阶段写法、排除式描述、一次只加一句等）见
[docs/02-人物替换.md](docs/02-人物替换.md)。

## 这个仓库里最有价值的东西

| # | 内容 | 为什么值得看 |
|---|---|---|
| **1** | **[通用技术手册](handbook/通用生成视频手册.md)** | 6300 行 / 18 章，从 8 GB 显卡的分块调参到字幕时间轴，全部是实测结论 |
| **2** | **[拼接的两个致命坑](docs/03-拼接.md)** | `select`+`fps` 静帧、`select` 逗号转义 —— 这两个坑曾让 4 段成片变成静态画面 |
| **3** | **[超分三链路实测](docs/04-超分.md)** | 1344→VSR / 1088p 原生 / 1088p→VSR，四段三个指标定量对比 |
| **4** | **[字幕音频偏移](docs/05-字幕.md)** | 全局互相关会掩盖速度差，必须分段测；还复盘了一次符号判断失误 |
| **5** | **[调度器三层温控](docs/06-批处理与温控.md)** | 熔断 88°C / 散热至 60°C / 定时重启，无人值守夜跑 15 段零失败 |
| **6** | **[验收记录](project/验收记录.md)** | 35 段逐条判断，含"哪版弃用、为什么"和用户原话 |

## 踩过的坑（按严重程度）

| # | 坑 | 排查耗时 |
|---|---|---|
| 1 | `select` + `fps` 丢帧 → 4 段静帧 | 3 小时 |
| 2 | 黑边描述与原片不符 → 11 段重跑 | 2 小时 |
| 3 | 命名规则不统一 → 3 次误判 | 2 小时 |
| 4 | 互相关符号搞反 → 字幕整体晚 2.2 秒 | 1 轮往返 |
| 5 | `select` 逗号转义（4 反斜杠） | 1 小时 |
| 6 | Whisper VAD 漏识别后半段 | 1 小时 |
| 7 | 参考视频缺帧 → 一段只生成一半 | 30 分钟 |

完整复盘见 `project/记录日志.md` §11。

## 已知遗留

| # | 项 | 状态 |
|---|---|---|
| 1 | S23 剪刀贴图不明显 | 用户已接受 |
| 2 | S2 黑边 138/139（原片 129/131） | 用户已接受 |
| 3 | 字幕第 12/21/22 句仅 0.40 秒 | 弹幕漏投，插值偏短，用户已接受 |
| 4 | 烧字幕失败（libass 字体名） | 改用 SRT 外挂上传 |
| 5 | `定稿/` `参数记录/` 目录建了但未填 | **本项目最大文档缺陷**，见手册 §0.1.1 |

## 致谢

部分文档结构与组织方式参考了
[1015677515/ai-school-op](https://github.com/1015677515/ai-school-op) 的开源实践。

角色人设图来源：[蓝色大肥鱼.com](https://xn--pssy23gqgbz2d718b.com/)

## 版权与许可

- 本作是粉丝二创。《总之就是非常可爱》原作：畑健二郎（小学馆），动画制作：Seven Arcs；
  OP《恋のうた》等曲目版权归原作方所有。**本仓库不包含任何原作素材。**
- 角色人设图来源见上方「致谢」，版权归原设计者；本项目仅作非商业展示与说明。
- 代码：**MIT**（见 [LICENSE](LICENSE)）。
- 文档、提示词、人设说明：**CC BY-NC 4.0**（见 [LICENSE-docs](LICENSE-docs)）。
- 生成模型 MiniMax H3 的社区许可对生成内容的发布地区有限制，复用前请自行阅读其许可。
