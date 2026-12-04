# -*- coding: utf-8 -*-
"""
CBSm 太阳射电频谱数据查看器
- 读取 CBSm FITS 文件（手动解析，不依赖 astropy）
- 合并两个波段（RL 极化，相同频率，取平均）
- 横轴时间、纵轴频率的动态频谱图
- 拖动选择时间范围、滑块调节数值上下限、选择颜色表
- 动态刷新、保存当前图像

依赖: numpy, matplotlib (pip install numpy matplotlib)
用法: python cbsm_viewer.py [FITS文件路径]
"""

import sys
import re
import struct
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime, timedelta

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.patches import Rectangle


# ============================================================
# FITS 文件解析
# ============================================================

def parse_fits_header(f, offset):
    """手动解析 FITS 头 (80字符卡片 × 36 per 2880-byte block, until END)"""
    cards = {}
    n = 0
    f.seek(offset)
    while True:
        block = f.read(2880)
        if len(block) < 2880:
            break
        n += 1
        done = False
        for i in range(0, 2880, 80):
            card = block[i:i + 80].decode('ascii', errors='ignore')
            if card.startswith('END'):
                done = True
                break
            key = card[:8].strip()
            if not key or '=' not in card[:9]:
                continue
            sval = card[10:].strip()
            if sval.startswith("'"):
                m = re.search(r"'(.*?)'", sval)
                cards[key] = m.group(1).strip() if m else ''
            else:
                cards[key] = sval.split('/')[0].strip()
        if done:
            break
    return cards, n, offset + n * 2880


def read_cbsm_fits(filepath):
    """
    读取 CBSm FITS 文件，返回:
      data_merged  — (频率, 时间) 合并后的二维数组
      freqs        — 频率轴 (MHz)
      time_secs    — 时间轴 (当天秒)
      time_labels  — 时间字符串列表 (HH:MM:SS)
      header       — 原始头字典
    """
    with open(filepath, 'rb') as f:
        # --- 主头 ---
        h, _, data_off = parse_fits_header(f, 0)
        NB = int(h['NAXIS3'])   # 波段数
        NF = int(h['NAXIS2'])   # 频率通道数
        NT = int(h['NAXIS1'])   # 时间样本数

        # --- 读取 BINTABLE 扩展 (Time, frequency) ---
        f.seek(0)
        blob = f.read()
        idx = blob.find(b'XTENSION')
        time_s = None
        freqs = None
        if idx >= 0:
            eh, _, edata_off = parse_fits_header(f, idx)
            # 解析字段
            fields = []
            t = 1
            while f'TFORM{t}' in eh:
                m = re.match(r'(\d+)([A-Z])', eh[f'TFORM{t}'])
                name = eh.get(f'TTYPE{t}', '').strip()
                fields.append((name, int(m.group(1)), m.group(2)))
                t += 1
            row_size = int(eh.get('NAXIS1', 0))
            f.seek(edata_off)
            row = f.read(row_size)
            pos = 0
            for name, rep, typ in fields:
                size = rep * {'D': 8, 'E': 4, 'J': 4, 'I': 2}[typ]
                chunk = row[pos:pos + size]
                pos += size
                if typ == 'D':
                    arr = struct.unpack(f'>{rep}d', chunk)
                elif typ == 'E':
                    arr = struct.unpack(f'>{rep}f', chunk)
                else:
                    arr = struct.unpack(f'>{rep}i', chunk)
                if name == 'Time':
                    time_s = np.array(arr, dtype=float)
                elif name == 'frequency':
                    freqs = np.array(arr, dtype=float)

        # 回退: 从头关键字构造坐标轴
        if freqs is None:
            fbeg = float(h.get('FREQBEG', 70.610046))
            fres = float(h.get('FREQRESO', 0.610352))
            freqs = fbeg + np.arange(NF) * fres
        if time_s is None:
            time_s = np.arange(NT) * 0.1

        # --- 读取主数据 (big-endian float32) ---
        count = NB * NF * NT
        f.seek(data_off)
        raw = np.fromfile(f, dtype='>f4', count=count)
        if raw.size < count:
            # 文件可能被扩展头覆盖了末尾，用 NaN 补齐
            raw = np.concatenate([raw, np.full(count - raw.size, np.nan, dtype='>f4')])
        data = raw.reshape(NB, NF, NT)  # (波段, 频率, 时间)

    # --- 清理损坏值 ---
    bands = []
    for b in range(NB):
        band = data[b].copy()  # (频率, 时间)
        bad = np.isnan(band) | (np.abs(band) > 1e9)
        n_bad = np.count_nonzero(bad)
        if n_bad > 0:
            finite_vals = band[~bad]
            if finite_vals.size > 0:
                med = np.median(finite_vals)
            else:
                med = 0.0
            band[bad] = med
        bands.append(band)

    # --- 合并波段 (RL 极化 → 取平均) ---
    if NB == 2:
        merged = (bands[0] + bands[1]) / 2.0
    else:
        merged = bands[0]

    # --- 时间标签 ---
    date_str = h.get('DATE_BEG', h.get('DATE-OBS', '2026-10-06T05:58:00'))
    date_str = date_str[:10]
    base = datetime.strptime(date_str, '%Y-%m-%d')
    time_labels = [(base + timedelta(seconds=float(s))).strftime('%H:%M:%S') for s in time_s]

    return merged, freqs, time_s, time_labels, h, NB, NF, NT


# ============================================================
# Tkinter + Matplotlib 查看器
# ============================================================

class CBSmViewer:
    COLORMAPS = [
        'jet', 'hot', 'viridis', 'plasma', 'inferno', 'magma',
        'coolwarm', 'seismic', 'RdBu_r', 'gnuplot2', 'turbo',
        'gray', 'rainbow', 'ocean',
    ]

    def __init__(self, root):
        self.root = root
        self.root.title("CBSm 太阳射电频谱查看器")
        self.root.geometry("1500x950")

        # 数据
        self.data = None       # (频率, 时间) merged
        self.freqs = None
        self.time_s = None     # 当天秒
        self.time_labels = None
        self.header = None
        self.n_bands = 0
        self.n_freq = 0
        self.n_time = 0
        self.extent = None     # [t0, t1, f0, f1] for imshow

        # 显示参数
        self.vmin = 0.0
        self.vmax = 1.0
        self.cmap_name = 'jet'
        self.xlim = None       # (t_min, t_max)
        self.ylim = None       # (f_min, f_max)

        # 交互状态
        self.drag_start = None
        self.drag_rect = None
        self.is_dragging = False

        # matplotlib 对象
        self.fig = None
        self.ax = None
        self.im = None
        self.cb = None
        self.canvas = None

        self._build_ui()

    # ---------- UI 构建 ----------

    def _build_ui(self):
        # 菜单栏
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)

        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="文件", menu=file_menu)
        file_menu.add_command(label="打开 FITS 文件...", command=self.load_file_dialog, accelerator="Ctrl+O")
        file_menu.add_separator()
        file_menu.add_command(label="保存图像...", command=self.save_image, accelerator="Ctrl+S")
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.root.quit)

        view_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="视图", menu=view_menu)
        view_menu.add_command(label="重置视图", command=self.reset_view)
        view_menu.add_command(label="全时间范围", command=self.full_time_range)

        # 主布局
        main_frame = ttk.Frame(self.root, padding="5")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        main_frame.rowconfigure(0, weight=1)

        # 左侧控制面板
        self._build_control_panel(main_frame)

        # 右侧绘图区
        self._build_plot_area(main_frame)

        # 快捷键
        self.root.bind('<Control-o>', lambda e: self.load_file_dialog())
        self.root.bind('<Control-s>', lambda e: self.save_image())

    def _build_control_panel(self, parent):
        ctrl = ttk.LabelFrame(parent, text="控制面板", padding="10")
        ctrl.grid(row=0, column=0, sticky=(tk.N, tk.S), padx=5, pady=5)

        # 文件信息
        info_frame = ttk.LabelFrame(ctrl, text="文件信息", padding="5")
        info_frame.pack(fill=tk.X, pady=5)
        self.info_label = ttk.Label(info_frame, text="未加载文件", wraplength=220, justify=tk.LEFT)
        self.info_label.pack(fill=tk.X)

        # 颜色表
        cmap_frame = ttk.LabelFrame(ctrl, text="颜色表", padding="5")
        cmap_frame.pack(fill=tk.X, pady=5)
        self.cmap_var = tk.StringVar(value='jet')
        cmap_combo = ttk.Combobox(cmap_frame, textvariable=self.cmap_var,
                                  values=self.COLORMAPS, state='readonly')
        cmap_combo.pack(fill=tk.X)
        cmap_combo.bind('<<ComboboxSelected>>', self._on_cmap_changed)

        # 数值范围 (滑块)
        range_frame = ttk.LabelFrame(ctrl, text="显示数值范围", padding="5")
        range_frame.pack(fill=tk.X, pady=5)

        ttk.Label(range_frame, text="下限:").pack(anchor=tk.W)
        vmin_row = ttk.Frame(range_frame)
        vmin_row.pack(fill=tk.X)
        self.vmin_var = tk.DoubleVar(value=0.0)
        self.vmin_scale = ttk.Scale(vmin_row, from_=0, to=1, orient=tk.HORIZONTAL,
                                    variable=self.vmin_var, command=self._on_slider_changed)
        self.vmin_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.vmin_entry = ttk.Entry(vmin_row, width=10, textvariable=self.vmin_var)
        self.vmin_entry.pack(side=tk.LEFT, padx=(3, 0))
        self.vmin_entry.bind('<Return>', self._on_entry_changed)

        ttk.Label(range_frame, text="上限:").pack(anchor=tk.W)
        vmax_row = ttk.Frame(range_frame)
        vmax_row.pack(fill=tk.X)
        self.vmax_var = tk.DoubleVar(value=1.0)
        self.vmax_scale = ttk.Scale(vmax_row, from_=0, to=1, orient=tk.HORIZONTAL,
                                    variable=self.vmax_var, command=self._on_slider_changed)
        self.vmax_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.vmax_entry = ttk.Entry(vmax_row, width=10, textvariable=self.vmax_var)
        self.vmax_entry.pack(side=tk.LEFT, padx=(3, 0))
        self.vmax_entry.bind('<Return>', self._on_entry_changed)

        ttk.Button(range_frame, text="自动范围 (5%-95%)", command=self.auto_range).pack(fill=tk.X, pady=(5, 0))
        ttk.Button(range_frame, text="重置范围", command=self.reset_range).pack(fill=tk.X)

        # 时间范围控制 (滑块+输入框)
        time_frame = ttk.LabelFrame(ctrl, text="时间范围", padding="5")
        time_frame.pack(fill=tk.X, pady=5)

        ttk.Label(time_frame, text="当前显示:").pack(anchor=tk.W)
        self.time_range_label = ttk.Label(time_frame, text="—", wraplength=220, justify=tk.LEFT)
        self.time_range_label.pack(fill=tk.X)

        # 开始时间
        ttk.Label(time_frame, text="开始:").pack(anchor=tk.W)
        tstart_row = ttk.Frame(time_frame)
        tstart_row.pack(fill=tk.X)
        self.tstart_var = tk.StringVar()
        self.tstart_scale = ttk.Scale(tstart_row, from_=0, to=1, orient=tk.HORIZONTAL,
                                      command=self._on_tslider_changed)
        self.tstart_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.tstart_entry = ttk.Entry(tstart_row, width=10, textvariable=self.tstart_var)
        self.tstart_entry.pack(side=tk.LEFT, padx=(3, 0))
        self.tstart_entry.bind('<Return>', self._on_time_entry_changed)

        # 结束时间
        ttk.Label(time_frame, text="结束:").pack(anchor=tk.W)
        tend_row = ttk.Frame(time_frame)
        tend_row.pack(fill=tk.X)
        self.tend_var = tk.StringVar()
        self.tend_scale = ttk.Scale(tend_row, from_=0, to=1, orient=tk.HORIZONTAL,
                                    command=self._on_tslider_changed)
        self.tend_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.tend_entry = ttk.Entry(tend_row, width=10, textvariable=self.tend_var)
        self.tend_entry.pack(side=tk.LEFT, padx=(3, 0))
        self.tend_entry.bind('<Return>', self._on_time_entry_changed)

        ttk.Button(time_frame, text="全时间范围", command=self.full_time_range).pack(fill=tk.X, pady=(5, 0))
        ttk.Button(time_frame, text="重置全部视图", command=self.reset_view).pack(fill=tk.X)

        # 频率范围
        freq_frame = ttk.LabelFrame(ctrl, text="频率范围", padding="5")
        freq_frame.pack(fill=tk.X, pady=5)

        ttk.Label(freq_frame, text="当前显示:").pack(anchor=tk.W)
        self.freq_range_label = ttk.Label(freq_frame, text="—", wraplength=220, justify=tk.LEFT)
        self.freq_range_label.pack(fill=tk.X)

        ttk.Button(freq_frame, text="全频率范围", command=self.full_freq_range).pack(fill=tk.X)

        # 操作提示
        hint_frame = ttk.LabelFrame(ctrl, text="操作提示", padding="5")
        hint_frame.pack(fill=tk.X, pady=5)
        hints = (
            "• 左键拖动: 框选缩放区域\n"
            "• 右键拖动: 框选平移\n"
            "• 滑块/输入: 调节数值范围\n"
            "• 时间滑块: 拖动调时间范围\n"
            "• 时间输入框: 输入 HH:MM:SS\n"
            "• 滚轮: 缩放"
        )
        ttk.Label(hint_frame, text=hints, wraplength=220, justify=tk.LEFT).pack(fill=tk.X)

        # 按钮
        btn_frame = ttk.Frame(ctrl)
        btn_frame.pack(fill=tk.X, pady=10)
        ttk.Button(btn_frame, text="打开文件", command=self.load_file_dialog).pack(fill=tk.X, pady=2)
        ttk.Button(btn_frame, text="保存图像", command=self.save_image).pack(fill=tk.X, pady=2)

    def _build_plot_area(self, parent):
        plot_frame = ttk.Frame(parent)
        plot_frame.grid(row=0, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        plot_frame.columnconfigure(0, weight=1)
        plot_frame.rowconfigure(0, weight=1)

        self.fig = Figure(figsize=(12, 8), dpi=100)
        self.ax = self.fig.add_subplot(111)

        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas.draw()
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # 鼠标事件
        self.canvas.mpl_connect('button_press_event', self._on_mouse_press)
        self.canvas.mpl_connect('button_release_event', self._on_mouse_release)
        self.canvas.mpl_connect('motion_notify_event', self._on_mouse_motion)
        self.canvas.mpl_connect('scroll_event', self._on_scroll)
        self.canvas.mpl_connect('motion_notify_event', self._on_mouse_move_readout)

        # 状态栏
        status_frame = ttk.Frame(plot_frame)
        status_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=(3, 0))
        self.readout_var = tk.StringVar(value="UTC —  ·  MHz —")
        ttk.Label(status_frame, textvariable=self.readout_var,
                  font=('Consolas', 11)).pack(side=tk.LEFT)
        self.tool_hint_var = tk.StringVar(value="")
        ttk.Label(status_frame, textvariable=self.tool_hint_var,
                  foreground='gray').pack(side=tk.RIGHT)

    # ---------- 数据加载 ----------

    def load_file_dialog(self):
        path = filedialog.askopenfilename(
            title="选择 CBSm FITS 文件",
            filetypes=[("FITS 文件", "*.fits"), ("所有文件", "*.*")]
        )
        if path:
            self.load_file(path)

    def load_file(self, filepath):
        try:
            data, freqs, time_s, time_labels, header, NB, NF, NT = read_cbsm_fits(filepath)
        except Exception as e:
            messagebox.showerror("错误", f"加载文件失败:\n{e}")
            return

        self.data = data
        self.freqs = freqs
        self.time_s = time_s
        self.time_labels = time_labels
        self.header = header
        self.n_bands = NB
        self.n_freq = NF
        self.n_time = NT

        # extent: [t_min, t_max, f_min, f_max]
        self.extent = [float(time_s[0]), float(time_s[-1]),
                       float(freqs[0]), float(freqs[-1])]

        # 初始视图 = 全范围
        self.xlim = (float(time_s[0]), float(time_s[-1]))
        self.ylim = (float(freqs[0]), float(freqs[-1]))

        # 更新信息
        self._update_info(filepath)
        self._update_range_labels()

        # 自动数值范围
        self.auto_range()

        # 同步时间滑块
        self._sync_time_sliders()

        # 绘图
        self._draw()
        messagebox.showinfo("成功",
            f"已加载: {filepath}\n"
            f"波段数: {NB} (已合并)\n"
            f"频率: {freqs[0]:.2f} - {freqs[-1]:.2f} MHz ({NF} 通道)\n"
            f"时间: {time_labels[0]} - {time_labels[-1]} ({NT} 样本)")

    def _update_info(self, filepath):
        h = self.header
        info = (
            f"文件: {filepath.split('/')[-1]}\n"
            f"波段: {self.n_bands} → 合并\n"
            f"频率: {self.freqs[0]:.1f}-{self.freqs[-1]:.1f} MHz\n"
            f"  ({self.n_freq} 通道, Δ={self.freqs[1]-self.freqs[0]:.3f})\n"
            f"时间: {self.time_labels[0]}-{self.time_labels[-1]}\n"
            f"  ({self.n_time} 样本)\n"
            f"单位: {h.get('BUNIT', '?')}\n"
            f"极化: {h.get('POLARIZA', '?')}"
        )
        self.info_label.config(text=info)

    # ---------- 数值范围 ----------

    def auto_range(self):
        if self.data is None:
            return
        self.vmin = float(np.percentile(self.data, 5))
        self.vmax = float(np.percentile(self.data, 95))
        self._sync_sliders()
        self._update_clim()

    def reset_range(self):
        self.auto_range()

    def _sync_sliders(self):
        """同步滑块范围和值"""
        if self.data is None:
            return
        p_lo = float(np.percentile(self.data, 0.1))
        p_hi = float(np.percentile(self.data, 99.9))
        if p_hi - p_lo < 1e-6:
            p_hi = p_lo + 1.0

        self.vmin_scale.config(from_=p_lo, to=p_hi)
        self.vmax_scale.config(from_=p_lo, to=p_hi)
        self.vmin_var.set(self.vmin)
        self.vmax_var.set(self.vmax)

    def _on_slider_changed(self, value=None):
        self.vmin = float(self.vmin_var.get())
        self.vmax = float(self.vmax_var.get())
        if self.vmax <= self.vmin:
            self.vmax = self.vmin + 1e-6
            self.vmax_var.set(self.vmax)
        self._update_clim()

    def _on_entry_changed(self, event=None):
        try:
            self.vmin = float(self.vmin_var.get())
            self.vmax = float(self.vmax_var.get())
            if self.vmax <= self.vmin:
                self.vmax = self.vmin + 1e-6
                self.vmax_var.set(self.vmax)
            self._update_clim()
        except ValueError:
            pass

    def _update_clim(self):
        """仅更新颜色范围，不重建图像"""
        if self.im is not None:
            self.im.set_clim(self.vmin, self.vmax)
            self.canvas.draw_idle()

    # ---------- 时间范围控件 ----------

    def _sync_time_sliders(self):
        """同步时间滑块的范围和位置"""
        if self.time_s is None:
            return
        t0 = float(self.time_s[0])
        t1 = float(self.time_s[-1])
        self.tstart_scale.config(from_=t0, to=t1)
        self.tend_scale.config(from_=t0, to=t1)
        self._set_time_ui(self.xlim[0], self.xlim[1])

    def _set_time_ui(self, t_start, t_end):
        """设置时间控件的显示值"""
        # 滑块
        self.tstart_var.set(t_start)
        self.tend_var.set(t_end)
        # 输入框: 显示可读的时间字符串
        self._time_to_entry(t_start, self.tstart_var)
        self._time_to_entry(t_end, self.tend_var)

    def _time_to_entry(self, t_sec, var):
        """将当天秒转为 HH:MM:SS 字符串填入输入框"""
        # 尝试找最接近的时间标签
        idx = int(np.clip(np.searchsorted(self.time_s, t_sec), 0, len(self.time_s) - 1))
        var.set(self.time_labels[idx])

    def _on_tslider_changed(self, value=None):
        """时间滑块拖动时回调"""
        try:
            t_start = float(self.tstart_var.get())
            t_end = float(self.tend_var.get())
            if t_end <= t_start:
                t_end = t_start + 1.0
                self.tend_var.set(t_end)
            self.xlim = (t_start, t_end)
            self._update_view()
            self._update_range_labels()
            # 更新输入框显示
            self._time_to_entry(t_start, self.tstart_var)
            self._time_to_entry(t_end, self.tend_var)
        except ValueError:
            pass

    def _on_time_entry_changed(self, event=None):
        """时间输入框回车回调"""
        try:
            # 尝试解析 HH:MM:SS 格式
            s1 = self.tstart_var.get().strip()
            s2 = self.tend_var.get().strip()
            t_start = self._parse_time_str(s1)
            t_end = self._parse_time_str(s2)
            if t_end <= t_start:
                t_end = t_start + 1.0
            self.xlim = (t_start, t_end)
            self._update_view()
            self._update_range_labels()
            # 更新滑块位置
            self.tstart_var.set(t_start)
            self.tend_var.set(t_end)
        except ValueError:
            # 如果解析失败，尝试当作秒数处理
            try:
                t_start = float(s1)
                t_end = float(s2)
                if t_end <= t_start:
                    t_end = t_start + 1.0
                self.xlim = (t_start, t_end)
                self._update_view()
                self._update_range_labels()
                self._time_to_entry(t_start, self.tstart_var)
                self._time_to_entry(t_end, self.tend_var)
            except ValueError:
                messagebox.showerror("错误", "时间格式应为 HH:MM:SS 或秒数")

    def _parse_time_str(self, s):
        """将 HH:MM:SS 转为当天秒"""
        parts = s.replace('.', ':').split(':')
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
        sec = float(parts[2]) if len(parts) > 2 else 0
        return h * 3600 + m * 60 + sec

    # ---------- 颜色表 ----------

    def _on_cmap_changed(self, event=None):
        self.cmap_name = self.cmap_var.get()
        if self.im is not None:
            self.im.set_cmap(self.cmap_name)
            self.canvas.draw_idle()

    # ---------- 绘图 ----------

    def _draw(self):
        """完整重绘 — 仅加载数据时调用"""
        if self.data is None:
            return

        # 先移除旧 colorbar，再 clear axes，避免空间被反复挤占
        if self.cb is not None:
            try:
                self.cb.ax.remove()
            except Exception:
                pass
            self.cb = None

        self.ax.clear()

        self.im = self.ax.imshow(
            self.data,
            aspect='auto',
            origin='lower',
            extent=self.extent,
            cmap=self.cmap_name,
            vmin=self.vmin,
            vmax=self.vmax,
            interpolation='nearest',
        )

        self.ax.set_xlabel('时间 (UTC)')
        self.ax.set_ylabel('频率 (MHz)')
        self.ax.set_title('CBSm 太阳射电动态频谱')

        # 颜色条 (仅创建一次)
        self.cb = self.fig.colorbar(self.im, ax=self.ax, label='强度 (SFU)')

        # 应用范围
        if self.xlim:
            self.ax.set_xlim(self.xlim)
        if self.ylim:
            self.ax.set_ylim(self.ylim)

        # X 轴刻度: 时间标签
        self._update_time_ticks()

        self.fig.tight_layout()
        self.canvas.draw_idle()

    def _update_view(self):
        """轻量刷新 — 只改 xlim/ylim 和刻度，不重建图像"""
        if self.im is None:
            return
        if self.xlim:
            self.ax.set_xlim(self.xlim)
        if self.ylim:
            self.ax.set_ylim(self.ylim)
        self._update_time_ticks()
        self.canvas.draw_idle()

    def _update_time_ticks(self):
        """在 X 轴显示时钟时间标签"""
        if self.time_s is None or self.xlim is None:
            return
        t_lo, t_hi = self.xlim
        # 在当前视图范围内均匀选 6-8 个刻度
        n_ticks = 7
        tick_secs = np.linspace(t_lo, t_hi, n_ticks)
        # 找到最接近的样本索引
        tick_labels = []
        tick_positions = []
        for s in tick_secs:
            idx = int(np.clip(np.searchsorted(self.time_s, s), 0, len(self.time_s) - 1))
            tick_positions.append(float(self.time_s[idx]))
            tick_labels.append(self.time_labels[idx][0:8])  # HH:MM:SS
        self.ax.set_xticks(tick_positions)
        self.ax.set_xticklabels(tick_labels, rotation=30, ha='right')

    def _update_range_labels(self):
        if self.time_s is None:
            return
        # 时间范围标签
        if self.xlim:
            t0, t1 = self.xlim
            i0 = int(np.clip(np.searchsorted(self.time_s, t0), 0, len(self.time_s) - 1))
            i1 = int(np.clip(np.searchsorted(self.time_s, t1), 0, len(self.time_s) - 1))
            self.time_range_label.config(
                text=f"{self.time_labels[i0]} — {self.time_labels[i1]}")
        # 频率范围标签
        if self.ylim:
            self.freq_range_label.config(
                text=f"{self.ylim[0]:.1f} — {self.ylim[1]:.1f} MHz")

    # ---------- 视图操作 ----------

    def full_time_range(self):
        if self.extent is None:
            return
        self.xlim = (self.extent[0], self.extent[1])
        self._set_time_ui(self.xlim[0], self.xlim[1])
        self._update_view()
        self._update_range_labels()

    def full_freq_range(self):
        if self.extent is None:
            return
        self.ylim = (self.extent[2], self.extent[3])
        self._update_view()
        self._update_range_labels()

    def reset_view(self):
        if self.extent is None:
            return
        self.xlim = (self.extent[0], self.extent[1])
        self.ylim = (self.extent[2], self.extent[3])
        self.auto_range()
        self._set_time_ui(self.xlim[0], self.xlim[1])
        self._update_view()
        self._update_range_labels()

    # ---------- 鼠标交互 ----------

    def _on_mouse_press(self, event):
        if event.inaxes != self.ax or self.data is None:
            return

        if event.button == 1:
            # 左键: 开始框选缩放
            self.drag_start = (event.xdata, event.ydata)
            self.is_dragging = True
            self.tool_hint_var.set("框选缩放中...")
        elif event.button == 3:
            # 右键: 框选平移 (居中)
            self.drag_start = (event.xdata, event.ydata)
            self.is_dragging = True
            self.tool_hint_var.set("框选平移中...")

    def _on_mouse_release(self, event):
        if not self.is_dragging or self.data is None:
            self.is_dragging = False
            self.drag_start = None
            return

        if event.inaxes != self.ax:
            # 在轴外释放: 取消
            if self.drag_rect is not None:
                self.drag_rect.remove()
                self.drag_rect = None
                self.canvas.draw_idle()
            self.is_dragging = False
            self.drag_start = None
            self.tool_hint_var.set("")
            return

        if self.drag_start is None:
            self.is_dragging = False
            return

        x0, y0 = self.drag_start
        x1, y1 = event.xdata, event.ydata

        # 移除选择矩形
        if self.drag_rect is not None:
            self.drag_rect.remove()
            self.drag_rect = None

        # 判断是否是有效拖动 (足够大)
        x_range = abs(x1 - x0)
        y_range = abs(y1 - y0)
        min_x = 0.01 * (self.extent[1] - self.extent[0])
        min_y = 0.01 * (self.extent[3] - self.extent[2])

        if event.button == 1 and x_range > min_x:
            # 左键: 框选缩放
            self.xlim = (min(x0, x1), max(x0, x1))
            if y_range > min_y:
                self.ylim = (min(y0, y1), max(y0, y1))
        elif event.button == 3 and x_range > min_x:
            # 右键: 平移 (将框选区域中心对齐当前视图中心)
            cx_cur = (self.xlim[0] + self.xlim[1]) / 2
            cy_cur = (self.ylim[0] + self.ylim[1]) / 2
            cx_sel = (x0 + x1) / 2
            cy_sel = (y0 + y1) / 2
            dx = cx_sel - cx_cur
            dy = cy_sel - cy_cur
            self.xlim = (self.xlim[0] + dx, self.xlim[1] + dx)
            self.ylim = (self.ylim[0] + dy, self.ylim[1] + dy)

        self._update_view()
        self._update_range_labels()
        self._set_time_ui(self.xlim[0], self.xlim[1])
        self.is_dragging = False
        self.drag_start = None
        self.tool_hint_var.set("")

    def _on_mouse_motion(self, event):
        if not self.is_dragging or event.inaxes != self.ax or self.drag_start is None:
            return

        # 更新选择矩形
        if self.drag_rect is not None:
            self.drag_rect.remove()

        x0, y0 = self.drag_start
        x1, y1 = event.xdata, event.ydata

        self.drag_rect = Rectangle(
            (min(x0, x1), min(y0, y1)),
            abs(x1 - x0), abs(y1 - y0),
            fill=False, edgecolor='white', linewidth=1.5, linestyle='--'
        )
        self.ax.add_patch(self.drag_rect)
        self.canvas.draw_idle()

    def _on_mouse_move_readout(self, event):
        """鼠标移动时更新坐标读数"""
        if event.inaxes != self.ax or self.data is None:
            return
        t = event.xdata
        f = event.ydata
        # 找到最近的时间索引
        idx_t = int(np.clip(np.searchsorted(self.time_s, t), 0, len(self.time_s) - 1))
        time_str = self.time_labels[idx_t]
        self.readout_var.set(f"UTC {time_str}  ·  {f:.2f} MHz")

    def _on_scroll(self, event):
        """滚轮缩放"""
        if event.inaxes != self.ax or self.data is None:
            return

        scale = 0.85 if event.step > 0 else 1.18
        xc = event.xdata
        yc = event.ydata

        xl, xh = self.xlim
        yl, yh = self.ylim

        self.xlim = (xc - (xc - xl) * scale, xc + (xh - xc) * scale)
        self.ylim = (yc - (yc - yl) * scale, yc + (yh - yc) * scale)

        self._update_view()
        self._update_range_labels()
        self._set_time_ui(self.xlim[0], self.xlim[1])

    # ---------- 保存图像 ----------

    def save_image(self):
        if self.data is None:
            messagebox.showwarning("警告", "没有数据可保存")
            return

        path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG 图像", "*.png"), ("PDF 文档", "*.pdf"),
                       ("JPEG 图像", "*.jpg"), ("SVG 矢量图", "*.svg"),
                       ("所有文件", "*.*")],
            initialfile="cbsm_spectrogram.png",
        )
        if path:
            try:
                self.fig.savefig(path, dpi=300, bbox_inches='tight')
                messagebox.showinfo("成功", f"图像已保存:\n{path}")
            except Exception as e:
                messagebox.showerror("错误", f"保存失败:\n{e}")


# ============================================================
# 入口
# ============================================================

def main():
    root = tk.Tk()
    app = CBSmViewer(root)

    # 命令行参数: 自动加载文件
    if len(sys.argv) > 1:
        root.after(100, lambda: app.load_file(sys.argv[1]))

    root.mainloop()


if __name__ == "__main__":
    main()
