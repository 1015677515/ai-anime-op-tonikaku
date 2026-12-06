# -*- coding: utf-8 -*-
"""最终 SRT（B方案）：前 3 行用 Whisper 校正，其余用弹幕 -1.085 偏移。

数据依据（2026-12-01 分段互相关实测）：
  · 本地时间 = B站时间 - 1.085（速度比 1.000000，残差 0.000 秒）
  · 但弹幕第一句（0.46 秒）比实际早约 1.9 秒 → 前段需要校正

B 方案：
  R1-R3（前 3 行，共 6 句）：用 Whisper 段落时间（本地音频实测）
    1.300-7.180  あとどれくらいの距離を月へ歩いたら
    7.180-13.080 あとどれくらいの寒い夜を重ねたら
   13.080-19.200 あとどれくらいのさよならを流したら
  R4 之后：用弹幕时间 - 1.085

  第 35 句「照らしてた、いつの世も」调到第 36 句之前。

输出：
  成片/字幕/中文_最终.srt
  成片/字幕/中日双语_最终.srt
"""
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
TXT = os.path.join(ROOT, "参考图与参考素材", "字幕文本.txt")
SUBDIR = os.path.join(ROOT, "成片", "字幕")
JSON_OUT = os.path.join(ROOT, "_analysis", "_sub_timeline_final.json")

SHIFT = -1.085       # 本地 = B站 - 1.085
CLEAN = re.compile(r"[\s、。「」？！…・,.!?]")

# 前 3 行用 Whisper 时间（本地实测）
WHISPER_HEAD = [
    (1.300, 7.180, [0, 1]),        # あとどれくらいの距離を / 月へ歩いたら
    (7.180, 13.080, [2, 3]),       # あとどれくらいの / 寒い夜を重ねたら
    (13.080, 19.200, [4, 5]),      # あとどれくらいの / さよならを流したら
]

# R4 起用弹幕时间（B站原始秒，稍后 -1.085）
# (B站时间, 弹幕原文, [歌词句索引], 备注)
DANMAKU_TAIL = [
    (20.39, "まぶたの奥の泉が枯れ果てる、とか", [6], ""),
    (26.30, "千年後もきっと続くだろう", [7], ""),
    (28.98, "そう思ってた空洞を", [8], ""),
    (32.80, "満たしてあふれてしまうほどの", [9], ""),
    (35.43, "この気持ちはなんだ？", [10], ""),
    (38.08, "每朝の「おはよう」", [12], "弹幕漏 第12句単純だよ"),
    (39.95, "映画みたいに青い夏の海を見て", [13], ""),
    (41.45, "通いところで居場所を知り", [14], "弹幕错字 通い→遠い"),
    (42.64, "今と今を重ねてく、フィルムのように", [15, 16], ""),
    (45.08, "何回も撮り直した", [17], "弹幕错字 した→しだ"),
    (47.42, "色褪せるより、彩るより、君のいる景色が濃いね", [18, 19], ""),
    (50.70, "信じてもいいかと訊かれた ただつたそれだけの問いだ", [22, 23], "漏 21,22；错字 ただつた→たった"),
    (56.43, "考えてるんだ、どんな時も", [24], "漏 第24句たったそれだけの問いだ"),
    (57.81, "あの声がつきまといながら", [25], ""),
    (59.52, "押してる、ずっと背中を", [26], ""),
    (60.14, "そうか、この気持ちが恋だ", [27], ""),
    (74.28, "千年前の灯火に伸ばした二本の指が", [28, 29], ""),
    (77.53, "千年後もずっと向こうで輝いてるといえば", [30, 31], ""),
    (80.41, "「信じてもいい」 そう聞こえた", [32], ""),
    (81.94, "まんまるな月、仰いだ", [33], ""),
    (83.46, "そうか、この気持ちが恋だ", [35], "漏 第35句照らしてた、いつの世も"),
]

# 第 35 句单独指定（调到第 36 句之前）：B站 83.59 秒
SENT35_BILI = 83.59


def mora(s):
    t = CLEAN.sub("", s)
    small = "ゃゅょっぁぃぅぇぉャュョッ"
    n = 0
    for c in t:
        n += 1
        if c in small:
            n -= 1
    return max(1, n)


def load_pairs():
    raw = open(TXT, encoding="utf-8").read().split("\n")
    items = [l.strip() for l in raw if l.strip()]
    return [[items[i], items[i + 1] if i + 1 < len(items) else ""]
            for i in range(0, len(items), 2)]


def main():
    os.makedirs(SUBDIR, exist_ok=True)
    pairs = load_pairs()
    print("歌词 %d 句" % len(pairs))
    print()

    sent = {}       # 索引 → (起, 止, 来源)

    # ---- 前 3 行（Whisper）----
    print("=== 前 3 行（Whisper 校正）===")
    for t0, t1, idxs in WHISPER_HEAD:
        tot_m = sum(mora(pairs[k][0]) for k in idxs) or 1
        dur = t1 - t0
        cur = t0
        for k in idxs:
            m = mora(pairs[k][0])
            d = dur * m / tot_m
            sent[k] = (round(cur, 3), round(cur + d, 3), "W")
            print("  第%-2d句 %-28s %7.3f-%7.3f" % (k + 1, pairs[k][0][:28], cur, cur + d))
            cur += d

    # ---- R4 之后（弹幕 -1.085）----
    print()
    print("=== R4 之后（弹幕 - %.3f）===" % abs(SHIFT))
    spans = []
    for i, (bt, txt, idxs, note) in enumerate(DANMAKU_TAIL):
        t0 = round(bt + SHIFT, 3)
        # 下一条的 B站时间
        nxt_b = DANMAKU_TAIL[i + 1][0] if i + 1 < len(DANMAKU_TAIL) else bt + 3.0
        t1 = round(nxt_b + SHIFT, 3)
        raw = t1 - t0
        truncated = False
        if raw > 10.0:      # 间奏
            tot_m = sum(mora(pairs[k][0]) for k in idxs) or 1
            t1 = round(t0 + tot_m * 0.28, 3)
            truncated = True
        spans.append({"t0": t0, "t1": t1, "text": txt, "idxs": idxs,
                      "note": note, "truncated": truncated, "raw": round(raw, 2)})

    for s in spans:
        idxs = s["idxs"]
        tot_m = sum(mora(pairs[k][0]) for k in idxs) or 1
        dur = s["t1"] - s["t0"]
        cur = s["t0"]
        for k in idxs:
            m = mora(pairs[k][0])
            d = dur * m / tot_m
            sent[k] = (round(cur, 3), round(cur + d, 3), "D")
            cur += d

    # ---- 第 35 句单独处理：调到第 36 句之前 ----
    # 弹幕 83.59 → 本地 82.505；第36句从 83.46-1.085 = 82.375 开始
    # 让 35 从 82.375 开始，36 紧随其后
    t35_start = round(SENT35_BILI + SHIFT, 3)      # 82.505
    t36 = sent.get(35)                              # 第36句当前 (82.375, ...)
    print()
    print("=== 第 35 句调整 ===")
    print("  原第36句: %.3f - %.3f" % (sent[35][0], sent[35][1]) if 35 in sent else "")
    # 让 35 占 82.375 → 82.505+0.6，36 往后顺延
    t35_s = round(sent[35][0], 3) if 35 in sent else 82.375     # 36 的原起点
    t35_e = round(t35_s + max(0.9, mora(pairs[34][0]) * 0.18), 3)
    t36_s = t35_e
    t36_e = round(t36_s + max(1.2, mora(pairs[35][0]) * 0.20), 3)
    sent[34] = (t35_s, t35_e, "D")      # 第35句（索引34）
    sent[35] = (t36_s, t36_e, "D")      # 第36句（索引35）
    print("  调整后 第35句: %.3f - %.3f  %s" % (t35_s, t35_e, pairs[34][0]))
    print("  调整后 第36句: %.3f - %.3f  %s" % (t36_s, t36_e, pairs[35][0]))

    # ---- 插值补齐 ----
    missing = [i for i in range(len(pairs)) if i not in sent]
    print()
    print("弹幕漏句补插值 %d 句：%s" % (len(missing), [i + 1 for i in missing]))
    for i in missing:
        prev = None
        for j in range(i - 1, -1, -1):
            if j in sent:
                prev = sent[j][1]; break
        nxt = None
        for j in range(i + 1, len(pairs)):
            if j in sent:
                nxt = sent[j][0]; break
        first = i
        while first > 0 and (first - 1) not in sent:
            first -= 1
        cnt = 0
        k = first
        while k < len(pairs) and k not in sent:
            cnt += 1; k += 1
        lo = prev if prev is not None else (nxt - 0.8 * cnt if nxt else 0.0)
        hi = nxt if nxt is not None else lo + 0.8 * cnt
        if hi - lo < 0.4 * cnt:
            hi = lo + 0.4 * cnt
        step = (hi - lo) / max(1, cnt)
        sent[i] = (round(lo + step * (i - first), 3),
                   round(lo + step * (i - first + 1), 3), "I")

    # ---- 组装 ----
    timeline = []
    for i in range(len(pairs)):
        jp, cn = pairs[i]
        st, et, src = sent[i]
        timeline.append({"start": st, "end": et, "jp": jp, "cn": cn, "src": src})

    # 单调
    for i in range(1, len(timeline)):
        if timeline[i]["start"] < timeline[i-1]["end"] - 0.01:
            timeline[i]["start"] = timeline[i-1]["end"]
        if timeline[i]["end"] <= timeline[i]["start"] + 0.15:
            timeline[i]["end"] = round(timeline[i]["start"] + 0.3, 3)

    print()
    print("=" * 104)
    print("%3s %7s %7s %5s %-30s %-5s %s"
          % ("#", "起", "止", "时长", "日文", "来源", "中文"))
    print("-" * 104)
    src_name = {"W": "Whisper", "D": "弹幕", "I": "插值"}
    for i, it in enumerate(timeline, 1):
        print("%3d %7.2f %7.2f %5.2f %-30s %-8s %s"
              % (i, it["start"], it["end"], it["end"] - it["start"],
                 it["jp"][:30], src_name.get(it["src"], "?"), it["cn"][:20]))

    # ---- 写 SRT ----
    def ts(sec):
        h = int(sec // 3600); m = int((sec % 3600) // 60); s = sec % 60
        return "%02d:%02d:%06.3f" % (h, m, s)

    def write(path, mode, enc="utf-8-sig"):
        buf = []
        for i, it in enumerate(timeline, 1):
            body = it["cn"] if mode == "cn" else (
                "%s\n%s" % (it["jp"], it["cn"]) if it["cn"] else it["jp"])
            buf.append("%d\r\n%s --> %s\r\n%s\r\n" % (i, ts(it["start"]), ts(it["end"]), body))
        with open(path, "wb") as f:
            f.write("\r\n".join(buf).encode(enc))

    outs = []
    for fn, mode in [("中文_最终.srt", "cn"), ("中日双语_最终.srt", "jp_cn")]:
        p = os.path.join(SUBDIR, fn)
        write(p, mode)
        outs.append(p)

    json.dump({"mode": "B_whisper_head_danmaku_tail", "shift": SHIFT,
               "tail_spans": [{"t0": s["t0"], "t1": s["t1"], "text": s["text"],
                               "idxs": s["idxs"], "note": s["note"]} for s in spans],
               "lines": timeline},
              open(JSON_OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print()
    for p in outs:
        print("%-24s %6d B" % (os.path.basename(p), os.path.getsize(p)))
    print()
    print("首句 %.2f 秒 → 末句 %.2f 秒" % (timeline[0]["start"], timeline[-1]["end"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())