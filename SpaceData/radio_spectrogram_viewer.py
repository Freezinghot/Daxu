"""
太阳射电频谱数据查看器
支持FITS格式的射电频谱数据，时间-频率二维图
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
from astropy.io import fits
from astropy.time import Time
import astropy.units as u
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
import matplotlib.colors as mcolors
from datetime import datetime, timedelta


class RadioSpectrogramViewer:
    def __init__(self, root):
        self.root = root
        self.root.title("太阳射电频谱数据查看器")
        self.root.geometry("1400x900")
        
        # 数据存储
        self.data = None          # 频谱数据 (频率, 时间)
        self.freqs = None         # 频率轴
        self.times = None         # 时间轴
        self.time_strs = None     # 时间字符串
        self.extent = None        # 图像范围 [t0, t1, f0, f1]
        
        # 显示参数
        self.vmin = None
        self.vmax = None
        self.cmap = 'jet'
        self.xlim = None
        self.ylim = None
        
        # 拖动选择相关
        self.drag_start = None
        self.drag_rect = None
        self.is_dragging = False
        
        # 创建UI
        self.create_menu()
        self.create_main_layout()
        self.create_control_panel()
        self.create_plot_area()
        
        # 绑定快捷键
        self.bind_shortcuts()
        
    def create_menu(self):
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)
        
        # 文件菜单
        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="文件", menu=file_menu)
        file_menu.add_command(label="打开FITS文件", command=self.load_file, accelerator="Ctrl+O")
        file_menu.add_separator()
        file_menu.add_command(label="保存图像", command=self.save_image, accelerator="Ctrl+S")
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.root.quit)
        
        # 视图菜单
        view_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="视图", menu=view_menu)
        view_menu.add_command(label="重置视图", command=self.reset_view)
        view_menu.add_command(label="全时间范围", command=self.full_time_range)
        
    def create_main_layout(self):
        # 主框架
        self.main_frame = ttk.Frame(self.root, padding="5")
        self.main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.main_frame.columnconfigure(1, weight=1)
        self.main_frame.rowconfigure(0, weight=1)
        
    def create_control_panel(self):
        # 控制面板框架
        control_frame = ttk.LabelFrame(self.main_frame, text="控制面板", padding="10")
        control_frame.grid(row=0, column=0, sticky=(tk.N, tk.S), padx=5, pady=5)
        
        # 文件信息
        info_frame = ttk.LabelFrame(control_frame, text="文件信息", padding="5")
        info_frame.pack(fill=tk.X, pady=5)
        
        self.info_label = ttk.Label(info_frame, text="未加载文件", wraplength=200)
        self.info_label.pack(fill=tk.X)
        
        # 颜色表选择
        cmap_frame = ttk.LabelFrame(control_frame, text="颜色表", padding="5")
        cmap_frame.pack(fill=tk.X, pady=5)
        
        self.cmap_var = tk.StringVar(value='jet')
        cmap_combo = ttk.Combobox(cmap_frame, textvariable=self.cmap_var, 
                                   values=['jet', 'hot', 'viridis', 'plasma', 'inferno', 
                                          'magma', 'coolwarm', 'seismic', 'RdBu_r', 'gnuplot2'])
        cmap_combo.pack(fill=tk.X)
        cmap_combo.bind('<<ComboboxSelected>>', self.on_cmap_changed)
        
        # 数值范围控制
        range_frame = ttk.LabelFrame(control_frame, text="数值范围 (DN)", padding="5")
        range_frame.pack(fill=tk.X, pady=5)
        
        # 最小值
        ttk.Label(range_frame, text="最小值:").pack(anchor=tk.W)
        self.vmin_var = tk.DoubleVar()
        self.vmin_entry = ttk.Entry(range_frame, textvariable=self.vmin_var)
        self.vmin_entry.pack(fill=tk.X)
        self.vmin_entry.bind('<Return>', self.on_range_changed)
        
        # 最大值
        ttk.Label(range_frame, text="最大值:").pack(anchor=tk.W)
        self.vmax_var = tk.DoubleVar()
        self.vmax_entry = ttk.Entry(range_frame, textvariable=self.vmax_var)
        self.vmax_entry.pack(fill=tk.X)
        self.vmax_entry.bind('<Return>', self.on_range_changed)
        
        ttk.Button(range_frame, text="应用", command=self.on_range_changed).pack(fill=tk.X, pady=5)
        ttk.Button(range_frame, text="自动范围", command=self.auto_range).pack(fill=tk.X)
        
        # 时间范围控制
        time_frame = ttk.LabelFrame(control_frame, text="时间范围", padding="5")
        time_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(time_frame, text="开始时间:").pack(anchor=tk.W)
        self.tstart_var = tk.StringVar()
        self.tstart_entry = ttk.Entry(time_frame, textvariable=self.tstart_var)
        self.tstart_entry.pack(fill=tk.X)
        
        ttk.Label(time_frame, text="结束时间:").pack(anchor=tk.W)
        self.tend_var = tk.StringVar()
        self.tend_entry = ttk.Entry(time_frame, textvariable=self.tend_var)
        self.tend_entry.pack(fill=tk.X)
        
        ttk.Button(time_frame, text="应用时间范围", command=self.apply_time_range).pack(fill=tk.X, pady=5)
        ttk.Button(time_frame, text="全时间范围", command=self.full_time_range).pack(fill=tk.X)
        
        # 操作提示
        hint_frame = ttk.LabelFrame(control_frame, text="操作提示", padding="5")
        hint_frame.pack(fill=tk.X, pady=5)
        
        hints = """
• 左键拖动：选择时间范围
• 滚轮：缩放
• 右键拖动：平移
• 双击：重置视图
        """
        ttk.Label(hint_frame, text=hints, wraplength=200).pack(fill=tk.X)
        
        # 按钮
        btn_frame = ttk.Frame(control_frame)
        btn_frame.pack(fill=tk.X, pady=10)
        
        ttk.Button(btn_frame, text="打开文件", command=self.load_file).pack(fill=tk.X, pady=2)
        ttk.Button(btn_frame, text="保存图像", command=self.save_image).pack(fill=tk.X, pady=2)
        ttk.Button(btn_frame, text="导出数据", command=self.export_data).pack(fill=tk.X, pady=2)
        
    def create_plot_area(self):
        # 绘图区域框架
        plot_frame = ttk.Frame(self.main_frame)
        plot_frame.grid(row=0, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        plot_frame.columnconfigure(0, weight=1)
        plot_frame.rowconfigure(0, weight=1)
        
        # 创建matplotlib图形
        self.fig = Figure(figsize=(12, 8), dpi=100)
        self.ax = self.fig.add_subplot(111)
        
        # 嵌入到tkinter
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas.draw()
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 添加工具栏
        toolbar = NavigationToolbar2Tk(self.canvas, plot_frame, pack_toolbar=False)
        toolbar.grid(row=1, column=0, sticky=(tk.W, tk.E))
        
        # 绑定鼠标事件
        self.canvas.mpl_connect('button_press_event', self.on_mouse_press)
        self.canvas.mpl_connect('button_release_event', self.on_mouse_release)
        self.canvas.mpl_connect('motion_notify_event', self.on_mouse_motion)
        self.canvas.mpl_connect('scroll_event', self.on_scroll)
        # self.canvas.mpl_connect('axes_enter_event', self.on_axes_enter)
        
    def bind_shortcuts(self):
        self.root.bind('<Control-o>', lambda e: self.load_file())
        self.root.bind('<Control-s>', lambda e: self.save_image())
        self.root.bind('<r>', lambda e: self.reset_view())
        self.root.bind('<f>', lambda e: self.full_time_range())
        
    def load_file(self, filepath=None):
        if filepath is None:
            filepath = filedialog.askopenfilename(
                title="选择FITS文件",
                filetypes=[("FITS文件", "*.fits"), ("所有文件", "*.*")]
            )
        
        if not filepath:
            return
            
        try:
            with fits.open(filepath) as hdul:
                self.parse_fits_data(hdul, filepath)
            self.update_info()
            self.auto_range()
            self.full_time_range()
            self.draw()
            messagebox.showinfo("成功", f"已加载文件: {filepath}")
        except Exception as e:
            messagebox.showerror("错误", f"加载文件失败:\n{str(e)}")
            
    def parse_fits_data(self, hdul, filepath):
        """解析FITS数据，支持多种射电频谱数据格式"""
        
        # 打印文件结构用于调试
        print("FITS文件结构:")
        hdul.info()
        
        # 尝试不同的数据读取方式
        data = None
        header = None
        
        # 方式1: 主HDU数据
        if hdul[0].data is not None:
            data = hdul[0].data
            header = hdul[0].header
            print(f"从主HDU读取数据: shape={data.shape}")
            
        # 方式2: 第一个扩展HDU
        elif len(hdul) > 1 and hdul[1].data is not None:
            data = hdul[1].data
            header = hdul[1].header
            print(f"从扩展HDU读取数据: shape={data.shape}")
            
        if data is None:
            raise ValueError("无法从FITS文件读取数据")
            
        # 处理数据维度
        if len(data.shape) == 3:
            # (时间, 频率, 极化) 或类似格式
            data = data[:, :, 0] if data.shape[2] > 1 else data.squeeze()
        elif len(data.shape) == 4:
            data = data[0, 0, :, :]
            
        # 确定数据方向 (频率, 时间) 或 (时间, 频率)
        # 通常射电频谱是时间作为横轴，频率作为纵轴
        if data.shape[0] < data.shape[1]:
            # 假设 (频率, 时间)
            self.data = data
            n_freq, n_time = data.shape
        else:
            # 假设 (时间, 频率)，转置
            self.data = data.T
            n_freq, n_time = self.data.shape
            
        print(f"数据形状: {self.data.shape} (频率, 时间)")
        
        # 读取频率轴
        self.freqs = self.read_axis(header, n_freq, 'FREQ', 'CRPIX3', 'CRVAL3', 'CDELT3')
        if self.freqs is None:
            self.freqs = self.read_axis(header, n_freq, 'FREQ', 'CRPIX2', 'CRVAL2', 'CDELT2')
        if self.freqs is None:
            # 默认频率轴 (MHz)
            self.freqs = np.linspace(100, 200, n_freq)
            print(f"使用默认频率范围: {self.freqs[0]:.1f}-{self.freqs[-1]:.1f} MHz")
            
        # 读取时间轴
        self.times, self.time_strs = self.read_time_axis(header, n_time, hdul)
        
        # 存储原始范围 - 使用float()确保是Python原生类型，避免numpy类型问题
        self.extent = [float(self.times[0]), float(self.times[-1]), 
                      float(self.freqs[0]), float(self.freqs[-1])]
        
        print(f"时间范围: {self.time_strs[0]} - {self.time_strs[-1]}")
        print(f"频率范围: {self.freqs[0]:.2f} - {self.freqs[-1]:.2f} MHz")
        
    def read_axis(self, header, n, axis_name, crpix_key, crval_key, cdelt_key):
        """读取坐标轴"""
        try:
            if crpix_key in header and crval_key in header:
                crpix = header[crpix_key]
                crval = header[crval_key]
                cdelt = header.get(cdelt_key, 1)
                axis = crval + (np.arange(n) - crpix + 1) * cdelt
                return axis
        except:
            pass
            
        # 尝试从注释或关键字读取
        for key in header.keys():
            if axis_name in str(header[key]).upper():
                print(f"找到频率相关关键字: {key} = {header[key]}")
                
        return None
        
    def read_time_axis(self, header, n_time, hdul):
        """读取时间轴"""
        times = np.arange(n_time)
        time_strs = [str(i) for i in range(n_time)]
        
        # 尝试从DATE-OBS和DATE-END计算
        try:
            if 'DATE-OBS' in header:
                date_obs = header['DATE-OBS']
                # 解析ISO时间字符串
                t_start = datetime.fromisoformat(date_obs.replace('Z', '+00:00').replace('T', ' ').split('.')[0])
                
                if 'DATE-END' in header:
                    date_end = header['DATE-END']
                    t_end = datetime.fromisoformat(date_end.replace('Z', '+00:00').replace('T', ' ').split('.')[0])
                elif 'TELAPSE' in header:
                    t_end = t_start + timedelta(seconds=float(header['TELAPSE']))
                else:
                    t_end = t_start + timedelta(seconds=60)  # 默认60秒
                    
                # 生成时间序列
                dt = (t_end - t_start) / n_time
                time_list = [t_start + i * dt for i in range(n_time)]
                times = [t.timestamp() for t in time_list]
                time_strs = [t.strftime('%Y-%m-%d %H:%M:%S') for t in time_list]
                return times, time_strs
        except Exception as e:
            print(f"时间解析失败: {e}")
            pass
            
        # 尝试从文件名解析时间
        try:
            import re
            # 匹配 CBSm2026-10-06T055800 格式
            match = re.search(r'(\d{4})-(\d{2})-(\d{2})T(\d{2})(\d{2})(\d{2})', str(hdul.filename()))
            if match:
                year, month, day, hour, minute, second = match.groups()
                t_start = datetime(int(year), int(month), int(day), 
                                  int(hour), int(minute), int(second))
                # 假设数据持续60秒，均匀分布
                duration = 60  # 默认60秒
                dt = duration / n_time
                time_list = [t_start + timedelta(seconds=i*dt) for i in range(n_time)]
                times = [t.timestamp() for t in time_list]
                time_strs = [t.strftime('%Y-%m-%d %H:%M:%S') for t in time_list]
                return times, time_strs
        except:
            pass
            
        # 使用默认时间
        time_strs = [f"T+{i}s" for i in range(n_time)]
        return times, time_strs
        
    def update_info(self):
        if self.data is None:
            return
            
        info = f"""文件: {self.filepath if hasattr(self, 'filepath') else 'Unknown'}
数据形状: {self.data.shape}
频率范围: {self.freqs[0]:.2f} - {self.freqs[-1]:.2f} MHz
时间范围: {self.time_strs[0]} - {self.time_strs[-1]}
数据范围: {self.data.min():.2e} - {self.data.max():.2e}
"""
        self.info_label.config(text=info)
        
    def auto_range(self):
        """自动设置数值范围"""
        if self.data is None:
            return
            
        # 使用百分位数设置范围
        self.vmin = np.percentile(self.data, 5)
        self.vmax = np.percentile(self.data, 95)
        
        self.vmin_var.set(f"{self.vmin:.4e}")
        self.vmax_var.set(f"{self.vmax:.4e}")
        
    def draw(self):
        """绘制频谱图"""
        if self.data is None:
            return
            
        self.ax.clear()
        
        # 绘制图像 - 始终使用完整的extent，只通过set_xlim/ylim控制显示范围
        im = self.ax.imshow(self.data, aspect='auto', origin='lower',
                           extent=self.extent, cmap=self.cmap,
                           vmin=self.vmin, vmax=self.vmax)
        
        # 设置标签
        self.ax.set_xlabel('Time')
        self.ax.set_ylabel('Frequency (MHz)')
        self.ax.set_title('Radio Spectrogram')
        
        # 设置x轴刻度为时间标签
        if len(self.times) > 0:
            n_ticks = min(6, len(self.times))
            tick_indices = np.linspace(0, len(self.times)-1, n_ticks, dtype=int)
            tick_positions = [self.times[i] for i in tick_indices]
            tick_labels = [self.time_strs[i][11:19] for i in tick_indices]  # 只显示时分秒
            self.ax.set_xticks(tick_positions)
            self.ax.set_xticklabels(tick_labels, rotation=45, ha='right')
            
        # 添加颜色条
        if hasattr(self, 'colorbar') and self.colorbar is not None:
            try:
                self.colorbar.remove()
            except:
                pass
        self.colorbar = self.fig.colorbar(im, ax=self.ax, label='Intensity (DN)')
        
        # 应用范围限制
        if self.xlim is not None:
            self.ax.set_xlim(self.xlim)
        if self.ylim is not None:
            self.ax.set_ylim(self.ylim)
            
        self.canvas.draw()
        
    def on_cmap_changed(self, event=None):
        self.cmap = self.cmap_var.get()
        self.draw()
        
    def on_range_changed(self, event=None):
        try:
            self.vmin = float(self.vmin_var.get())
            self.vmax = float(self.vmax_var.get())
            self.draw()
        except ValueError:
            messagebox.showerror("错误", "请输入有效的数值")
            
    def apply_time_range(self):
        try:
            tstart_str = self.tstart_var.get()
            tend_str = self.tend_var.get()
            
            # 解析时间字符串并转换为MJD或timestamp
            # 这里简化处理，假设输入的是索引
            if tstart_str.isdigit() and tend_str.isdigit():
                i0, i1 = int(tstart_str), int(tend_str)
                self.xlim = [self.times[i0], self.times[i1]]
            else:
                # 尝试匹配时间字符串
                for i, ts in enumerate(self.time_strs):
                    if tstart_str in ts:
                        t0 = self.times[i]
                    if tend_str in ts:
                        t1 = self.times[i]
                self.xlim = [t0, t1]
                
            self.draw()
        except Exception as e:
            messagebox.showerror("错误", f"时间范围设置失败: {str(e)}")
            
    def full_time_range(self):
        # 从extent获取原始范围，避免numpy数组引用问题
        self.xlim = [self.extent[0], self.extent[1]]
        self.ylim = [self.extent[2], self.extent[3]]
        self.tstart_var.set(self.time_strs[0])
        self.tend_var.set(self.time_strs[-1])
        self.draw()
        
    def reset_view(self):
        self.xlim = None
        self.ylim = None
        self.auto_range()
        self.draw()
        
    def on_mouse_press(self, event):
        if event.inaxes != self.ax:
            return
            
        if event.button == 1:  # 左键 - 开始拖动选择
            self.drag_start = (event.xdata, event.ydata)
            self.is_dragging = True
            
    def on_mouse_release(self, event):
        if not self.is_dragging or event.inaxes != self.ax:
            return
            
        if event.button == 1 and self.drag_start is not None:  # 左键释放
            x0, y0 = self.drag_start
            x1, y1 = event.xdata, event.ydata
            
            # 如果拖动距离足够大，应用选择
            if abs(x1 - x0) > 0.01 * (self.times[-1] - self.times[0]):
                self.xlim = [min(x0, x1), max(x0, x1)]
                self.ylim = [min(y0, y1), max(y0, y1)]
                self.draw()
                
            # 清除选择矩形
            if self.drag_rect is not None:
                self.drag_rect.remove()
                self.drag_rect = None
                self.canvas.draw()
                
        self.is_dragging = False
        self.drag_start = None
        
    def on_mouse_motion(self, event):
        if not self.is_dragging or event.inaxes != self.ax:
            return
            
        # 更新选择矩形
        if self.drag_rect is not None:
            self.drag_rect.remove()
            
        x0, y0 = self.drag_start
        x1, y1 = event.xdata, event.ydata
        
        width = x1 - x0
        height = y1 - y0
        
        self.drag_rect = Rectangle((x0, y0), width, height, 
                                   fill=False, edgecolor='white', linewidth=2)
        self.ax.add_patch(self.drag_rect)
        self.canvas.draw()
        
    def on_scroll(self, event):
        """鼠标滚轮缩放"""
        if event.inaxes != self.ax:
            return
            
        scale = 0.9 if event.step > 0 else 1.1
        
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        
        xcenter = event.xdata
        ycenter = event.ydata
        
        new_xlim = [xcenter - (xcenter - xlim[0]) * scale,
                   xcenter + (xlim[1] - xcenter) * scale]
        new_ylim = [ycenter - (ycenter - ylim[0]) * scale,
                   ycenter + (ylim[1] - ycenter) * scale]
        
        self.xlim = new_xlim
        self.ylim = new_ylim
        self.draw()
        
    def save_image(self):
        if self.data is None:
            messagebox.showwarning("警告", "没有数据可保存")
            return
            
        filepath = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG图像", "*.png"), ("PDF文档", "*.pdf"), 
                      ("JPEG图像", "*.jpg"), ("所有文件", "*.*")]
        )
        
        if filepath:
            try:
                self.fig.savefig(filepath, dpi=300, bbox_inches='tight')
                messagebox.showinfo("成功", f"图像已保存到: {filepath}")
            except Exception as e:
                messagebox.showerror("错误", f"保存失败: {str(e)}")
                
    def export_data(self):
        """导出数据到文本文件"""
        if self.data is None:
            messagebox.showwarning("警告", "没有数据可导出")
            return
            
        filepath = filedialog.asksaveasfilename(
            defaultextension=".npz",
            filetypes=[("NumPy压缩文件", "*.npz"), ("NumPy文件", "*.npy")]
        )
        
        if filepath:
            try:
                np.savez(filepath, 
                        data=self.data, 
                        freqs=self.freqs, 
                        times=self.times,
                        time_strs=self.time_strs)
                messagebox.showinfo("成功", f"数据已导出到: {filepath}")
            except Exception as e:
                messagebox.showerror("错误", f"导出失败: {str(e)}")


def main():
    root = tk.Tk()
    app = RadioSpectrogramViewer(root)
    
    # 如果提供了命令行参数，自动加载文件
    import sys
    if len(sys.argv) > 1:
        app.load_file(sys.argv[1])
        
    root.mainloop()


if __name__ == "__main__":
    main()
