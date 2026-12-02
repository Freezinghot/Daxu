import matplotlib.pyplot as plt
import numpy as np
from astropy.io import fits

# 读取FITS文件
fits_path = r'D:\data\second\aia.lev1_euv_12s.2023-01-13T101458Z.171.image_lev1.fits'

# 打开FITS文件
with fits.open(fits_path) as hdul:
    # 打印文件信息
    print("FITS文件信息:")
    hdul.info()
    
    # 获取数据（AIA数据在第一个扩展中）
    data = hdul[1].data
    header = hdul[1].header
    
    print(f"\n数据形状: {data.shape}")
    print(f"数据类型: {data.dtype}")
    print(f"数据范围: {data.min()} - {data.max()}")
    print(f"数据均值: {data.mean():.2f}")

# 创建图像显示
fig, axes = plt.subplots(1, 2, figsize=(14, 6))

# 左图：对数刻度显示（适合太阳EUV图像）
ax1 = axes[0]
img_data = data.astype(float)
img_data[img_data <= 0] = 1e-10  # 避免对数计算问题
img_lg10 = np.log10(img_data)
vmin, vmax = np.min(img_lg10), np.max(img_lg10)
im1 = ax1.imshow(img_lg10, cmap='hot', origin='lower', vmin=vmin, vmax=vmax)
ax1.set_title('Log Scale')
ax1.set_xlabel('X (pixels)')
ax1.set_ylabel('Y (pixels)')
plt.colorbar(im1, ax=ax1, label='Log10(DN)')

# 右图：线性刻度，自动调整对比度
ax2 = axes[1]
vmin, vmax = np.percentile(data, [1, 99.5])
im2 = ax2.imshow(data, cmap='hot', origin='lower', vmin=vmin, vmax=vmax)
ax2.set_title('Linear Scale (1-99.5%)')
ax2.set_xlabel('X (pixels)')
ax2.set_ylabel('Y (pixels)')
plt.colorbar(im2, ax=ax2, label='DN')

plt.tight_layout()
plt.savefig('sun_image.png', dpi=150, bbox_inches='tight')
plt.show()

print("\n图像已保存到: sun_image.png")