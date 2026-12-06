# -*- coding: utf-8 -*-
"""分段测量 B站音频 与 本地音频 的时间偏移（判断是否存在速度差异）。

为什么需要：
  全局互相关只给单一偏移（-1.090 秒）。
  但如果两段音频「时长不同」（B站 92.18s vs 本地 90.01s），
  说明存在速度差异或片头/片尾长度不同，单一偏移会在后半段累积误差。

方法：
  把 B站音频切成若干窗口，每个窗口在本地音频中做局部互相关，
  得到「该时间点的最优偏移」。若偏移随时间线性变化 → 存在速度差。

输出：
  每个采样点的 (B站时间, 本地时间, 局部偏移)
"""
import os
import sys
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
LOCAL = os.path.join(ROOT, "_analysis", "_tmp", "audio_16k.wav")
BILI = os.path.join(ROOT, "_analysis", "_tmp", "bili_p1_audio.wav")

WIN_SEC = 6.0        # 每窗口时长
STEP_SEC = 8.0       # 窗口间隔
SEARCH_SEC = 6.0     # 搜索范围 ±


def read(path):
    w = wave.open(path, "rb")
    n, sr = w.getnframes(), w.getframerate()
    ch = w.getnchannels()
    a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    w.close()
    return a, sr


def main():
    a_loc, sr = read(LOCAL)
    a_bil, _ = read(BILI)
    print("本地 %.2f 秒 / B站 %.2f 秒 @ %d Hz"
          % (len(a_loc) / sr, len(a_bil) / sr, sr))

    win = int(WIN_SEC * sr)
    step = int(STEP_SEC * sr)
    search = int(SEARCH_SEC * sr)

    print()
    print("=== 分段局部互相关 ===")
    print("%8s %10s %10s %10s %8s"
          % ("B站时间", "匹配本地", "局部偏移", "相关峰", "备注"))
    print("-" * 60)

    results = []
    t_bil = 0
    while t_bil + win <= len(a_bil):
        seg = a_bil[t_bil:t_bil + win]
        seg = seg - seg.mean()
        seg_e = np.sqrt((seg ** 2).sum()) + 1e-9

        # 在本地音频的 [t_bil - search, t_bil + search] 范围内搜索
        lo = max(0, t_bil - search)
        hi = min(len(a_loc) - win, t_bil + search)
        if hi <= lo:
            t_bil += step
            continue

        cand = a_loc[lo:hi + win]
        cand = cand - cand.mean()

        # FFT 互相关
        n = len(cand) + len(seg) - 1
        nfft = 1 << (n - 1).bit_length()
        f1 = np.fft.rfft(seg, nfft)
        f2 = np.fft.rfft(cand, nfft)
        cc = np.fft.irfft(f2 * np.conj(f1), nfft)

        valid = cc[:len(cand) - len(seg) + 1]
        best = int(np.argmax(valid))
        peak = float(valid[best])
        # 归一化相关
        norm_c = np.sqrt((cand[best:best + win] ** 2).sum()) + 1e-9
        corr = peak / (seg_e * norm_c)

        loc_pos = lo + best
        offset = (loc_pos - t_bil) / sr

        note = ""
        if corr < 0.3:
            note = "★低相关"
        results.append((t_bil / sr, loc_pos / sr, offset, corr))
        print("%8.2f %10.2f %10.3f %10.3f %8s"
              % (t_bil / sr, loc_pos / sr, offset, corr, note))

        t_bil += step

    # ---- 线性拟合 ----
    good = [(b, l, o, c) for b, l, o, c in results if c > 0.3]
    if len(good) >= 3:
        bs = np.array([g[0] for g in good])
        ls = np.array([g[1] for g in good])
        # 最小二乘：local = a * bili + b
        A = np.vstack([bs, np.ones(len(bs))]).T
        a, b = np.linalg.lstsq(A, ls, rcond=None)[0]
        print()
        print("=== 线性拟合（local = a × bili + b）===")
        print("  a = %.6f   b = %.4f" % (a, b))
        print("  → 速度比 = %.6f（1.0 表示同速）" % a)
        print("  → 若 a ≈ 1，则纯平移 b = %.3f 秒" % b)
        resid = ls - (a * bs + b)
        print("  → 残差 最大 %.3f 秒 / 均方根 %.3f 秒"
              % (np.abs(resid).max(), np.sqrt((resid ** 2).mean())))

        print()
        print("=== 关键时间点映射 ===")
        for t in [0.46, 14.44, 35.43, 50.70, 60.14, 74.28, 83.46]:
            print("  弹幕 %6.2f 秒 → 本地 %7.3f 秒（拟合）" % (t, a * t + b))
    else:
        print()
        print("★ 有效样本不足（%d 个），无法拟合" % len(good))

    return 0


if __name__ == "__main__":
    sys.exit(main())