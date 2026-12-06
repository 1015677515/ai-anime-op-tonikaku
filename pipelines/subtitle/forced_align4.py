# -*- coding: utf-8 -*-
"""歌词对齐 V4：有效时间轴映射（跳过间奏）。

核心思路
--------
Whisper 识别段之间存在间奏（如 61.54 → 73.40 的 11.86 秒空白）。
若直接在真实时间轴上按字数比例分配，跨间奏的句子会被拉长到十几秒。

解法：建立「有效时间轴」
  真实时间：  段1[1.30-7.18] 段2[7.18-13.08] ... 段25[59.90-61.54] [间奏11.86s] 段26[73.40-75.10] ...
  有效时间：  段1[0.00-5.88] 段2[5.88-11.78] ... 段25[58.60-60.24]  段26[60.24-61.94] ...
              ← 把所有段的时长首尾相接，抹掉间奏

然后在有效时间轴上按「歌词字数比例」分配 36 句，
最后把每句的起止「有效时间」反查成「真实时间」。

输出：
  成片/字幕/歌词.srt
  成片/字幕/歌词_bilingual.ass
  _analysis/_sub_timeline.json
"""
import argparse
import json
import os
import re
import sys
import time
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

ROOT = r"<PROJECT_ROOT>"
WAV16 = os.path.join(ROOT, "_analysis", "_tmp", "audio_16k.wav")
TXT = os.path.join(ROOT, "参考图与参考素材", "字幕文本.txt")
SUBDIR = os.path.join(ROOT, "成片", "字幕")
JSON_OUT = os.path.join(ROOT, "_analysis", "_sub_timeline.json")
RECOG_OUT = os.path.join(ROOT, "_analysis", "_whisper_result.json")

CLEAN = re.compile(r"[\s、。「」？！…・,.]")


def load_pairs():
    raw = open(TXT, encoding="utf-8").read().split("\n")
    items = [l.strip() for l in raw if l.strip()]
    out = []
    for i in range(0, len(items), 2):
        out.append([items[i], items[i + 1] if i + 1 < len(items) else ""])
    return out


def read_wav16():
    w = wave.open(WAV16, "rb")
    n, sr = w.getnframes(), w.getframerate()
    a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    w.close()
    return a, sr


def transcribe(a, model_size="medium", lang="ja"):
    from faster_whisper import WhisperModel
    m = WhisperModel(model_size, device="cpu", compute_type="int8",
                     download_root=os.path.expanduser("~/.cache/whisper-models"))
    t0 = time.time()
    it, info = m.transcribe(
        a, language=lang, beam_size=5, word_timestamps=True,
        vad_filter=False, condition_on_previous_text=False,
    )
    segs = []
    for s in it:
        words = []
        if s.words:
            for w in s.words:
                words.append({"t0": round(w.start, 3), "t1": round(w.end, 3), "w": w.word})
        segs.append({"t0": round(s.start, 3), "t1": round(s.end, 3),
                     "text": s.text.strip(), "words": words})
    print("识别 %.1f 秒，%d 段" % (time.time() - t0, len(segs)))
    return segs


def align_v4(pairs, segs):
    """有效时间轴映射对齐。"""
    # 1. 段时长与有效累计
    durs = [s["t1"] - s["t0"] for s in segs]
    eff_start = [0.0]
    for d in durs:
        eff_start.append(eff_start[-1] + d)
    total_eff = eff_start[-1]

    # 2. 把段合并成「连续区间」，处理段间重叠/微小间隙
    blocks = []
    for i, s in enumerate(segs):
        blocks.append({
            "real0": s["t0"], "real1": s["t1"],
            "eff0": eff_start[i], "eff1": eff_start[i + 1],
        })

    def eff_to_real(e):
        """有效时间 → 真实时间"""
        e = max(0.0, min(total_eff, e))
        for b in blocks:
            if b["eff0"] <= e <= b["eff1"]:
                frac = 0.0 if b["eff1"] == b["eff0"] else (e - b["eff0"]) / (b["eff1"] - b["eff0"])
                return b["real0"] + (b["real1"] - b["real0"]) * frac
        return blocks[-1]["real1"]

    # 3. 歌词按字数比例在有效时间轴上分配
    lens = [max(1, len(CLEAN.sub("", jp))) for jp, _ in pairs]
    total_len = sum(lens)

    timeline = []
    acc = 0.0
    for (jp, cn), n in zip(pairs, lens):
        span = total_eff * n / total_len
        e0, e1 = acc, acc + span
        acc = e1
        t0 = eff_to_real(e0)
        t1 = eff_to_real(e1)
        timeline.append({"start": round(t0, 3), "end": round(t1, 3), "jp": jp, "cn": cn,
                         "eff": [round(e0, 3), round(e1, 3)]})

    # 4. ★ 关键修正：找出所有「段间间隙」，若某句的区间跨越间隙，就在间隙中点截断
    #    这解决「一句话被间奏拉长到十几秒」的问题
    gaps = []
    for i in range(len(segs) - 1):
        g0, g1 = segs[i]["t1"], segs[i + 1]["t0"]
        if g1 - g0 > 1.0:      # 超过 1 秒算作间奏
            gaps.append((g0, g1, (g0 + g1) / 2))
    if gaps:
        print("检测到 %d 处间奏：" % len(gaps))
        for g0, g1, mid in gaps:
            print("  %.2f – %.2f 秒（%.2f 秒），中点 %.2f" % (g0, g1, g1 - g0, mid))

        for it in timeline:
            for g0, g1, mid in gaps:
                # 句子起点在间隙之前、终点在间隙之后 → 截断到「间隙起点」
                # 理由：人声在 g0 就结束了，后面的 11.86 秒是纯间奏
                if it["start"] < g0 and it["end"] > g1:
                    old_end = it["end"]
                    # 按字数比例把该句压缩到 [start, g0]
                    n = max(1, len(CLEAN.sub("", it["jp"])))
                    expect = n * 0.201      # 与全文一致的每字时长
                    new_end = min(g0, it["start"] + expect)
                    it["end"] = round(max(it["start"] + 0.6, new_end), 3)
                    it["cut_by_gap"] = True
                    it["orig_end"] = round(old_end, 3)
                    break

    # 5. 收尾：单调 + 最小 0.3 秒
    for i in range(len(timeline)):
        if timeline[i]["end"] <= timeline[i]["start"] + 0.22:
            timeline[i]["end"] = round(timeline[i]["start"] + 0.32, 3)
        if i > 0 and timeline[i]["start"] < timeline[i - 1]["end"] - 0.02:
            timeline[i]["start"] = timeline[i - 1]["end"]
            if timeline[i]["end"] <= timeline[i]["start"] + 0.18:
                timeline[i]["end"] = round(timeline[i]["start"] + 0.32, 3)
    return timeline, total_eff, blocks


def write_srt(timeline, path):
    def ts(sec):
        h = int(sec // 3600); m = int((sec % 3600) // 60); s = sec % 60
        return "%02d:%02d:%06.3f" % (h, m, s)

    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        for i, it in enumerate(timeline, 1):
            f.write("%d\r\n" % i)
            f.write("%s --> %s\r\n" % (ts(it["start"]), ts(it["end"])))
            f.write("%s\r\n\r\n" % it["cn"])


def write_ass(timeline, path, W=1920, H=1088):
    """双语 ASS：GRAND ESCAPE 风格 55px + 方案B弹入动效"""
    def ts(sec):
        h = int(sec // 3600); m = int((sec % 3600) // 60)
        s = int(sec % 60); cs = int(round((sec - int(sec)) * 100))
        if cs >= 100:
            cs = 99
        return "%d:%02d:%02d.%02d" % (h, m, s, cs)

    header = (
        "[Script Info]\n"
        "Title: NCOP Subtitle\n"
        "ScriptType: v4.00+\n"
        "PlayResX: %d\nPlayResY: %d\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: JP,Source Han Serif SC,55,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,40,40,108,1\n"
        "Style: CN,Source Han Serif SC,55,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,1,2,40,40,45,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    ) % (W, H)

    FX = ("{\\fad(120,80)\\blur3\\t(0,300,\\blur0)"
          "\\fscy80\\t(0,300,\\fscy100)"
          "\\move($center,$middle+18,$center,$middle,0,300)}")

    with open(path, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(header)
        for it in timeline:
            st, et = ts(it["start"]), ts(it["end"])
            f.write("Dialogue: 0,%s,%s,JP,,0,0,0,,%s%s\n" % (st, et, FX, it["jp"]))
            if it["cn"]:
                f.write("Dialogue: 0,%s,%s,CN,,0,0,0,,%s%s\n" % (st, et, FX, it["cn"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="medium")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()

    os.makedirs(SUBDIR, exist_ok=True)
    pairs = load_pairs()
    print("歌词 %d 句" % len(pairs))

    if a.reuse and os.path.exists(RECOG_OUT):
        segs = json.load(open(RECOG_OUT, encoding="utf-8"))
        print("复用识别结果 %d 段" % len(segs))
    else:
        audio, sr = read_wav16()
        segs = transcribe(audio, a.model)
        json.dump(segs, open(RECOG_OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    timeline, total_eff, blocks = align_v4(pairs, segs)
    real_total = blocks[-1]["real1"] - blocks[0]["real0"]
    print("真实跨度 %.2f 秒，有效跨度 %.2f 秒（跳过间奏 %.2f 秒）"
          % (real_total, total_eff, real_total - total_eff))

    print()
    print("=== 对齐结果 ===")
    print("%3s %7s %7s %6s %-28s %s" % ("#", "起", "止", "时长", "日文", "中文"))
    print("-" * 102)
    for i, it in enumerate(timeline, 1):
        print("%3d %7.2f %7.2f %5.2f %-28s %s"
              % (i, it["start"], it["end"], it["end"] - it["start"],
                 it["jp"][:28], it["cn"][:24]))

    srt = os.path.join(SUBDIR, "歌词.srt")
    ass = os.path.join(SUBDIR, "歌词_bilingual.ass")
    write_srt(timeline, srt)
    write_ass(timeline, ass)
    json.dump({"mode": "effective_timeline", "lines": timeline},
              open(JSON_OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print()
    print("SRT → %s" % srt)
    print("ASS → %s" % ass)
    return 0


if __name__ == "__main__":
    sys.exit(main())