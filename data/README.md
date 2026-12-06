# data · 索引与配置

| 文件 | 大小 | 内容 |
|---|---|---|
| `prompts_index.csv` | 2.1 KB | 40 段的提示词索引（版本/帧数/角色/原片区间） |
| `tasks.json` | 3.8 KB | 夜跑任务清单（15 段配置） |
| `sub_timeline_final.json` | 8.8 KB | 字幕最终时间轴（36 句，首句 1.30s → 末句 86.38s） |
| `audio_offset.json` | 0.1 KB | 音频偏移测量结果（分段互相关，-1.085 秒） |

## prompts_index.csv 字段

```csv
unit,version,prompt,frames_run,frames_deliver,who,orig_range,seed,note
S2,v4,S2_v4.txt,141,141,A,f0168–f0308,0,
```

| 字段 | 含义 |
|---|---|
| `unit` | 段名 |
| `version` | 最终采用的版本 |
| `prompt` | 提示词文件名 |
| `frames_run` | 运行帧数（生成时传模型，须 17k+5） |
| `frames_deliver` | 交付帧数（裁尾后） |
| `who` | 角色（对应 `<Picture N>` 顺序） |
| `orig_range` | 原片帧区间 |
| `seed` | 一采 seed（本项目全程 0） |
| `note` | 备注 |

## ★ 本项目缺失的字段

参考其他开源项目，本索引**缺少**以下字段（本项目未系统记录）：

- 参考图文件名与 `<Picture N>` 顺序
- 参考视频文件名
- 分块参数（head/ff/seq）
- 耗时与显存峰值

**这是本项目的遗留缺陷**，见 `handbook/通用生成视频手册.md` §0.1.1。
后续项目应用 `pipelines/core/param_recorder.py` 自动记录这些字段。

## tasks.json 字段

| 字段 | 含义 |
|---|---|
| `id` | 段名，须与 `prompts/<id>_v*.txt` 对应 |
| `who` | 角色，如 `A` / `A,B` / `C,D,E` |
| `start` / `end` | 原片起止帧 |
| `deliver` | 交付帧数 |
| `run` | 运行帧数（须 17k+5） |
| `ref` | 参考视频目录 |
| `priority` | 优先级（1=重跑，5=新段） |
| `note` | 备注 |
