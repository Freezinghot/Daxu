# -*- coding: utf-8 -*-
"""
读取澳大利亚 ASWFC / IPS Learmonth 太阳射电频谱仪数据（*.srs），
按指定时间窗口提取频谱，并绘制动态频谱图（横轴时间，纵轴频率）。

文件格式（Learmonth，2 个波段）：
    帧头      8 字节 : year, month, day, hour(UTC), minute, second, data_ok, unused
    波段A头   8 字节 : start_freq(2B,大端) end_freq(2B) resbw(2B) ref_level(1B) range(1B)
    波段A数据 401 字节
    波段B头   8 字节 : 同上
    波段B数据 401 字节
    单帧 826 字节，约每 3 秒一帧，时间均为 UTC。

用法：改下面“配置区”的路径与时间，然后 python read_srs_spectrum.py
"""

import numpy as np
import matplotlib
matplotlib.use("Agg")          # 后台渲染直接存图；想弹交互窗口就注释掉这一行
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import datetime

# Windows 下显示中文（没有这些字体时会自动回退，不影响出图）
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# ============================ 配置区 ============================
SRS_FILE   = r"D:\data\second\LM230508.srs"     # 你的 srs 文件
START_TIME = "08:20:00"      # 时间窗口起（UTC），默认 08:20，自行修改
END_TIME   = "08:30:00"      # 时间窗口止（UTC），默认 08:30
WINDOW_DATE = "auto"         # "auto"=用文件里最后一天；也可写 "2023-05-08"

VALUE_MODE = "raw"           # raw / signed / calib，见下方说明
OUT_PNG    = r"D:\data\second\LM230508_spectrum.png"
# ================================================================

RECORD_SIZE = 826
NCHAN       = 401
HDR_LEN     = 8
BANDHDR_LEN = 8
DATA_OFF    = HDR_LEN + 2 * BANDHDR_LEN          # 24
BAND_OFF    = [DATA_OFF, DATA_OFF + NCHAN]       # 24, 425


def read_srs(path, value_mode="raw"):
    """读取 Learmonth *.srs 文件。

    返回 dict:
        "times":  datetime64[s] 数组，长度 n_frame（UTC）
        "bands":  [ {freq, data, ref, rng, nchan}, ... ]，data 形状 (n_frame, n_freq)
        "unit":   纵/色标单位文字
    """
    raw = np.fromfile(path, dtype=np.uint8)
    n_frame = raw.size // RECORD_SIZE
    if raw.size % RECORD_SIZE:
        print(f"[警告] 文件尾部 {raw.size % RECORD_SIZE} 字节不完整，已忽略")
    buf = raw[:n_frame * RECORD_SIZE].reshape(n_frame, RECORD_SIZE)

    # ---- 帧头 → 时间 ----
    y  = buf[:, 0].astype(int)
    year  = np.where(y >= 90, y + 1900, y + 2000)
    month = buf[:, 1].astype(int)
    day   = buf[:, 2].astype(int)
    hour  = buf[:, 3].astype(int)
    minu  = buf[:, 4].astype(int)
    sec   = buf[:, 5].astype(int)
    times = np.array([datetime(a, b, c, d, e, f)
                      for a, b, c, d, e, f in
                      zip(year, month, day, hour, minu, sec)], dtype="datetime64[s]")

    # ---- 波段头 + 数据 ----
    bands = []
    for i in range(2):
        h0 = HDR_LEN + i * BANDHDR_LEN          # 波段头起始
        bh = buf[:, h0:h0 + BANDHDR_LEN].astype(np.int32)
        f_start = (bh[:, 0] << 8) | bh[:, 1]     # 大端 uint16，单位 MHz
        f_end   = (bh[:, 2] << 8) | bh[:, 3]
        ref     = bh[:, 6].astype(np.int8)       # 参考电平 dBm
        rng     = bh[:, 7].astype(np.int8)       # 动态范围 dB

        # 频率轴：首点=start，步长=(end-start)/401（线性、自低向高）
        fs, fe = int(f_start[0]), int(f_end[0])
        freq = fs + (fe - fs) / NCHAN * np.arange(NCHAN)

        d = buf[:, BAND_OFF[i]:BAND_OFF[i] + NCHAN]
        val = d.astype(np.float32)
        if value_mode == "signed":               # BOM 文档口径：数据是 dBm，负数按 +256 存储
            val[d >= 128] -= 256.0
        elif value_mode == "calib":              # 参考电平 + 满量程换算（本文件 range=0，不可用）
            val = ref[0] + val / 255.0 * rng[0]

        bands.append({"freq": freq, "data": val,
                      "ref": int(ref[0]), "rng": int(rng[0]), "nchan": NCHAN})

    unit = {"raw": "相对功率 (raw 0-255)", "signed": "功率 (dBm)",
            "calib": "功率 (dBm)"}[value_mode]
    return {"times": times, "bands": bands, "unit": unit}


def select_window(times, start_hms, end_hms, date_hint="auto"):
    """按 “日期 + 时分秒” 挑选时间窗口内的帧，返回布尔索引。"""
    tod = times.astype("datetime64[s]").astype(object)   # → datetime 对象数组
    hhmmss = np.array([t.hour * 10000 + t.minute * 100 + t.second for t in tod])
    a = int(start_hms.replace(":", ""))
    b = int(end_hms.replace(":", ""))

    day = times.astype("datetime64[D]")
    if date_hint == "auto":
        keep_day = day[-1]                       # 文件最后一天的日期
    else:
        keep_day = np.datetime64(date_hint, "D")

    mask = (hhmmss >= a) & (hhmmss <= b) & (day == keep_day)
    if not mask.any():                           # 一天跨了两种日期时退回只按时刻筛
        mask = (hhmmss >= a) & (hhmmss <= b)
    return mask


def plot_spectrum(res, mask, title, out_png, unit):
    times = res["times"]
    bands = res["bands"]
    t_sel = times[mask]

    if t_sel.size == 0:
        print(f"[提示] 时间窗口 {title} 内没有数据，请修改 START_TIME / END_TIME")
        return None

    print(f"窗口 {title}：{t_sel.size} 帧，UTC {t_sel[0]} ~ {t_sel[-1]}")
    t_num = mdates.date2num(t_sel.astype("datetime64[us]").astype(object))

    fig, axes = plt.subplots(len(bands), 1, figsize=(14, 7.5), sharex=True)
    if len(bands) == 1:
        axes = [axes]

    for ax, b in zip(axes, bands):
        data = b["data"][mask, :]
        f, t = b["freq"], t_num
        vmin, vmax = np.percentile(data, [2, 99.5])          # 拉伸对比度
        if vmax <= vmin:
            vmax = vmin + 1
        pm = ax.pcolormesh(t, f, data.T, shading="nearest",
                           cmap="jet", vmin=vmin, vmax=vmax)
        ax.set_ylabel("Frequency (MHz)")
        ax.set_title(f"Band {f[0]:.0f}-{f[-1]:.0f} MHz  |  {b['ref']} dBm / {b['rng']} dB",
                     fontsize=10)
        ax.set_ylim(f[0], f[-1])
        cb = fig.colorbar(pm, ax=ax, pad=0.01)
        cb.set_label(unit)

    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
    axes[-1].xaxis.set_major_locator(mdates.AutoDateLocator())
    axes[-1].set_xlabel("Time (UTC)")
    plt.setp(axes[-1].get_xticklabels(), rotation=30, ha="right")

    fig.suptitle(f"Learmonth Solar Radio Spectrograph  {title}", fontsize=12)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    print(f"图片已保存：{out_png}")
    return out_png


if __name__ == "__main__":
    res = read_srs(SRS_FILE, VALUE_MODE)
    t = res["times"]
    print(f"文件 {SRS_FILE}")
    print(f"  帧数 {t.size}（约 3 s / 帧），UTC 覆盖 {t[0]} ~ {t[-1]}")

    mask = select_window(t, START_TIME, END_TIME, WINDOW_DATE)
    plot_spectrum(res, mask, f"{WINDOW_DATE if WINDOW_DATE != 'auto' else str(t[-1].astype('datetime64[D]'))} "
                             f"{START_TIME}-{END_TIME}", OUT_PNG, res["unit"])
