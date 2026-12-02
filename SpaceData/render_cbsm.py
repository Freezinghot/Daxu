# -*- coding: utf-8 -*-
"""纯Python渲染CBSm射电频谱全图 (无numpy依赖), 输出PNG"""
import struct, zlib, math, re
from datetime import datetime, timedelta

PATH = 'D:/data/second/CBSm2026-10-06T055800.fits'
OUT_PREFIX = 'D:/data/second/cbsm'

# ---------- FITS解析 ----------
def parse_header(f, offset):
    cards, n = {}, 0
    f.seek(offset)
    while True:
        block = f.read(2880)
        if len(block) < 2880:
            break
        n += 1
        done = False
        for i in range(0, 2880, 80):
            card = block[i:i+80].decode('ascii', errors='ignore')
            if card.startswith('END'):
                done = True; break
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

with open(PATH, 'rb') as f:
    h, nh, data_off = parse_header(f, 0)
    NB, NF, NT = int(h['NAXIS3']), int(h['NAXIS2']), int(h['NAXIS1'])
    print('数据形状 (波段,频率,时间) =', (NB, NF, NT))
    print('DATE-BEG:', h.get('DATE-BEG'))
    print('BUNIT:', h.get('BUNIT'), '| POLARIZA:', h.get('POLARIZA'))

    f.seek(0)
    blob = f.read()
    idx = blob.find(b'XTENSION')
    time_s = freqs = None
    if idx >= 0:
        eh, enh, edata_off = parse_header(f, idx)
        if str(eh.get('XTENSION', '')).startswith('BINTABLE'):
            fields = []
            t = 1
            while ('TFORM%d' % t) in eh:
                m = re.match(r'(\d+)([A-Z])', eh['TFORM%d' % t])
                name = eh.get('TTYPE%d' % t, '').strip()
                fields.append((name, int(m.group(1)), m.group(2)))
                t += 1
            f.seek(edata_off)
            row = f.read(int(eh.get('NAXIS1', 0)))
            pos = 0
            for name, rep, typ in fields:
                size = rep * {'D': 8, 'E': 4, 'J': 4, 'I': 2}[typ]
                chunk = row[pos:pos + size]; pos += size
                if typ == 'D':
                    arr = struct.unpack('>%dd' % rep, chunk)
                else:
                    arr = struct.unpack('>%df' % rep, chunk)
                if name == 'Time':
                    time_s = arr
                elif name == 'frequency':
                    freqs = arr
    if freqs is None:
        freqs = [float(h['FREQBEG']) + i * float(h['FREQRESO']) for i in range(NF)]
    if time_s is None:
        time_s = [i * 0.1 for i in range(NT)]

    f.seek(data_off)
    main = f.read(NB * NF * NT * 4)
vals = struct.unpack('>%df' % (NB * NF * NT), main)
print('坐标轴: 频率 %.2f-%.2f MHz, 时间 %.1f-%.1f s(当天)' % (freqs[0], freqs[-1], time_s[0], time_s[-1]))
print('时间起点 =', str(timedelta(seconds=time_s[0])))

# 时间->日期时刻
date_str = h.get('DATE-BEG', '2026-10-06T05:58:00')[:10]
base = datetime.strptime(date_str, '%Y-%m-%d')
def t2str(ts):
    t = base + timedelta(seconds=ts)
    return t.strftime('%H:%M:%S')

# ---------- 提取各波段2D数组并清理损坏值 ----------
bands = []
for b in range(NB):
    off = b * NF * NT
    arr = [vals[off + i * NT + j] for i in range(NF) for j in range(NT)]
    clean = []
    bad = 0
    for v in arr:
        if math.isnan(v) or abs(v) > 1e9:
            clean.append(None); bad += 1
        else:
            clean.append(v)
    finite = [v for v in clean if v is not None]
    med = sorted(finite)[len(finite) // 2]
    clean = [med if v is None else v for v in clean]
    bands.append(clean)
    print('波段%d: 清理%d个损坏值, 中位数=%.1f' % (b, bad, med))

# ---------- 合并(平均) ----------
merged = []
n_px = NF * NT
for i in range(n_px):
    merged.append((bands[0][i] + bands[1][i]) / 2.0)

# ---------- 灰度/伪彩色映射 ----------
# 用1%-99%分位截断
def percentiles(arr, ps):
    smp = sorted(arr[::37])
    out = []
    for p in ps:
        out.append(smp[int(len(smp) * p / 100)])
    return out
p1, p50, p99, p999 = percentiles(merged, [1, 50, 99, 99.9])
print('显示范围: p1=%.1f, p50=%.1f, p99=%.1f' % (p1, p50, p99))

# 近似inferno色表控制点 (t:0-1 -> rgb)
STOPS = [(0.0, (0, 0, 4)), (0.15, (24, 15, 61)), (0.3, (86, 20, 95)),
         (0.45, (140, 41, 88)), (0.6, (185, 81, 66)), (0.75, (223, 134, 48)),
         (0.9, (249, 202, 82)), (1.0, (252, 255, 164))]
def colormap(t):
    t = max(0.0, min(1.0, t))
    for k in range(len(STOPS) - 1):
        t0, c0 = STOPS[k]; t1, c1 = STOPS[k + 1]
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            return tuple(int(c0[j] + (c1[j] - c0[j]) * f) for j in range(3))
    return STOPS[-1][1]

def make_png(arr, w, h, path):
    raw = bytearray()
    for row in range(h):
        raw.append(0)  # filter none
        base = row * w
        for col in range(w):
            v = arr[base + col]
            t = (v - p1) / (p99 - p1)
            raw.extend(colormap(t))
    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(raw), 6)) + chunk(b'IEND', b'')
    with open(path, 'wb') as fo:
        fo.write(png)
    print('已保存:', path, '(%dx%d, %.1f MB)' % (w, h, len(png) / 1e6))

# ---------- 渲染 ----------
# 时间方向抽样: 全部7198点太宽, 每2个取1 -> 3599
TS = 2
w = NT // TS
h = NF
for name, arr in (('merged', merged), ('band0', bands[0]), ('band1', bands[1])):
    img = [0.0] * (w * h)
    for r in range(h):
        src = r * NT
        dst = r * w
        for c in range(w):
            j = src + c * TS
            img[dst + c] = arr[j] if TS == 1 else (arr[j] + arr[j + TS - 1]) / 2
    make_png(img, w, h, '%s_%s.png' % (OUT_PREFIX, name))

with open('%s_info.txt' % OUT_PREFIX, 'w') as fo:
    fo.write('文件: %s\n' % PATH)
    fo.write('频率: %.2f - %.2f MHz (%d通道, 分辨率 %.3f MHz)\n' % (freqs[0], freqs[-1], NF, freqs[1] - freqs[0]))
    fo.write('时间: %s - %s UTC (%d样本, 间隔约0.1s)\n' % (t2str(time_s[0]), t2str(time_s[-1]), NT))
    fo.write('单位: %s | 显示范围: %.0f - %.0f (1%%-99%%截断)\n' % (h.get('BUNIT'), p1, p99))
    fo.write('图像布局: 横轴=时间(左->右), 纵轴=频率(下->上), 色标=亮度\n')
print('完成')
