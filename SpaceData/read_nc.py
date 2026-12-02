import struct
import numpy as np
from datetime import datetime
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from pytz import timezone


def read_learmonth_srs(filepath):
    """
    读取 BOM Learmonth 太阳射电 srs 文件 (LMyymmdd.srs)
    返回:
        times: list[datetime] UTC
        bands: list[dict]
            {
                "freq_axis": np.array(MHz),
                "ref_level": dBm,
                "range": dBm,
                "data": np.array(n_scan, n_freq)  # dBm
            }
    """
    fp = open(filepath, "rb")
    times = []
    band0_list = []
    band1_list = []

    while True:
        # 读取8字节记录头
        hdr = fp.read(8)
        if len(hdr) < 8:
            break
        y, mo, d, h, mi, s, data_ok, unused = struct.unpack("<8B", hdr)
        # 年份判断
        if y >= 90:
            year = 1900 + y
        else:
            year = 2000 + y
        t = datetime(year, mo, d, h, mi, s)#.astimezone(timezone('UTC'))
        times.append(t)

        # ===== Band 0 header (8B) =====
        b0_hdr = fp.read(8)
        if len(b0_hdr) <8: break
        f0_start, f0_end, res0, ref0, rng0 = struct.unpack("<HHHbb", b0_hdr)
        # Band0 data 401 bytes
        b0_raw = fp.read(401)
        raw0 = np.frombuffer(b0_raw, dtype=np.uint8)
        raw0_int = raw0.astype(np.int16)
        mask = raw0_int >= 128
        raw0_int[mask] = 256 + (raw0_int[mask] & 0x7F)
        db0 = ref0 + (raw0_int / 255.0) * rng0
        band0_list.append(db0)

        # ===== Band 1 header (8B) =====
        b1_hdr = fp.read(8)
        if len(b1_hdr) <8: break
        f1_start, f1_end, res1, ref1, rng1 = struct.unpack("<HHHbb", b1_hdr)
        b1_raw = fp.read(401)
        raw1 = np.frombuffer(b1_raw, dtype=np.uint8)
        raw1_int = raw1.astype(np.int16)
        mask = raw1_int >=128
        raw1_int[mask] = 256 + (raw1_int[mask] & 0x7F)
        db1 = ref1 + (raw1_int / 255.0) * rng1
        band1_list.append(db1)

    fp.close()
    # 构造频率轴（同文件所有帧频率配置一致）
    freq0 = np.linspace(f0_start, f0_end, 401)
    freq1 = np.linspace(f1_start, f1_end, 401)

    bands = [
        {"freq_axis": freq0, "ref_level": ref0, "range": rng0, "data": np.array(band0_list)},
        {"freq_axis": freq1, "ref_level": ref1, "range": rng1, "data": np.array(band1_list)},
    ]
    return times, bands


if __name__ == "__main__":
    srs_path = "D:/data/second/LM230508.srs"
    # 时间范围 UTC，默认 08:20 ~ 08:30，按需修改
    time_start = datetime(2026, 11, 20, 8, 20, 0)
    time_end   = datetime(2026, 11, 20, 8, 30, 0)
    times, bands = read_learmonth_srs(srs_path)
    t_arr = np.array(times)
    # 时间筛选mask
    time_mask = (t_arr >= time_start) & (t_arr <= time_end)
    t_filtered = t_arr[time_mask]
    t_num = mdates.date2num(t_filtered)

    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(14, 7), sharex=True)
    axes = [ax0, ax1]

    for idx, b in enumerate(bands):
        ax = axes[idx]
        data_filtered = b["data"][time_mask, :]
        freq = b["freq_axis"]

        # pcolormesh: X=时间, Y=频率
        im = ax.pcolormesh(t_num, freq, data_filtered.T, shading="auto", cmap="jet")
        ax.set_title(f"Band {idx} | {freq[0]:.1f} ~ {freq[-1]:.1f} MHz", fontsize=11)
        ax.set_ylabel("Frequency [MHz]")
        plt.colorbar(im, ax=ax, label="Power [dBm]")

    # X轴时间格式化
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
    ax1.xaxis.set_major_locator(mdates.MinuteLocator(interval=1))
    plt.xticks(rotation=30)
    plt.xlabel("Time (UTC)")

    plt.suptitle(f"Learmonth Solar Radio Dynamic Spectrum | {time_start.date()}", y=0.98)
    plt.tight_layout()
    plt.show()
