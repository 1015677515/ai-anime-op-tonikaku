# -*- coding: utf-8 -*-
"""用波形互相关计算「B站音频」与「本地音频」的时间偏移。

原理：
  两段音频内容相同（同一首 OP），只是起点不同。
  用互相关找最大相似点，即得到偏移量。

输出：
  偏移量（秒），并据此修正字幕时间轴

用法:
  python find_audio_offset.py
"""
import os
import sys
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"<PROJECT_ROOT>"
LOCAL = os.path.join(ROOT, "_analysis", "_tmp", "audio_16k.wav")
BILI = os.path.join(ROOT, "_analysis", "_tmp", "bili_p1_audio.wav")


def read(path):
    w = wave.open(path, "rb")
    n, sr = w.getnframes(), w.getframerate()
    ch = w.getnchannels()
    a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    w.close()
    return a, sr


def envelope(a, sr, hop_ms=10):
    """短时能量包络（降采样，便于快速互相关）"""
    hop = int(sr * hop_ms / 1000)
    n = len(a) // hop
    e = np.array([np.sqrt((a[i * hop:(i + 1) * hop] ** 2).mean()) for i in range(n)],
                 dtype=np.float32)
    return e, hop_ms / 1000.0


def main():
    for p in (LOCAL, BILI):
        if not os.path.exists(p):
            print("★ 缺失 %s" % p)
            return 1

    a_loc, sr1 = read(LOCAL)
    a_bil, sr2 = read(BILI)
    print("本地音频 %.2f 秒 @ %d Hz" % (len(a_loc) / sr1, sr1))
    print("B站音频 %.2f 秒 @ %d Hz" % (len(a_bil) / sr2, sr2))

    # 用统一 10ms 包络
    e_loc, dt1 = envelope(a_loc, sr1, 10)
    e_bil, dt2 = envelope(a_bil, sr2, 10)
    print("包络帧数: 本地 %d, B站 %d" % (len(e_loc), len(e_bil)))

    # 归一化
    e_loc = (e_loc - e_loc.mean()) / (e_loc.std() + 1e-9)
    e_bil = (e_bil - e_bil.mean()) / (e_bil.std() + 1e-9)

    # 互相关（用 FFT 加速）
    n = len(e_loc) + len(e_bil) - 1
    nfft = 1 << (n - 1).bit_length()
    f1 = np.fft.rfft(e_loc, nfft)
    f2 = np.fft.rfft(e_bil, nfft)
    corr = np.fft.irfft(f1 * np.conj(f2), nfft)
    # 只取合理范围（±15 秒）
    max_lag = int(15 / dt1)
    lags = np.concatenate([np.arange(0, max_lag), np.arange(-max_lag, 0)])
    vals = np.concatenate([corr[:max_lag], corr[-max_lag:]])
    best_i = int(np.argmax(vals))
    best_lag = int(lags[best_i])
    best_val = float(vals[best_i])

    offset = best_lag * dt1
    print()
    print("=== 互相关结果 ===")
    print("最佳 lag = %d 帧 (%.3f 秒)" % (best_lag, offset))
    print("相关系数 = %.3f" % (best_val / len(e_loc)))

    # 解释：lag > 0 表示 B站音频比本地「滞后」offset 秒
    if offset > 0:
        print()
        print("→ B站音频比本地晚 %.3f 秒" % offset)
        print("→ 若要用 B站弹幕时间轴，本地时间 = B站时间 - %.3f" % offset)
    elif offset < 0:
        print()
        print("→ B站音频比本地早 %.3f 秒" % abs(offset))
        print("→ 本地时间 = B站时间 + %.3f" % abs(offset))
    else:
        print()
        print("→ 两者对齐，无需偏移")

    # 保存
    import json
    out = os.path.join(ROOT, "_analysis", "_audio_offset.json")
    json.dump({"offset_sec": round(offset, 4),
               "lag_frames": best_lag,
               "dt": dt1,
               "corr": round(best_val / len(e_loc), 4),
               "local_dur": round(len(a_loc) / sr1, 3),
               "bili_dur": round(len(a_bil) / sr2, 3)},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print()
    print("已保存 %s" % os.path.basename(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())