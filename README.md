# gpt-image-denoise

清理 GPT Image 生图常见的伪影：颗粒噪点、鱼鳞状周期纹理、随机亮斑、过度锐化光晕。

两条路线：

| 路线 | 依赖 | 状态 |
|---|---|---|
| `classical` 免训练基线 | numpy / scipy，纯 CPU | 可用，已在合成数据上测试 |
| `latent` 潜空间残差网络（FLUX.2-VAE + 小 UNet） | torch / diffusers，建议 GPU | 推理、训练代码完整并通过测试；**尚无训练好的权重** |

## 安装

```bash
pip install -e .                 # classical
pip install -e ".[latent]"       # + 潜空间模型
pip install -e ".[dev]"          # + 测试 / 基准
```

## 使用

```bash
gpt-denoise analyze   -i img.png                         # 无参考伪影测量
gpt-denoise classical -i in/ -o out/                     # 默认 --strength auto
gpt-denoise classical -i in/ -o out/ -s 1.5 --side-by-side
gpt-denoise synth     -i clean/ -o degraded/ --random    # 生成合成退化图

# 潜空间模型（需要 GPU 与 HuggingFace 访问以下载 FLUX.2-VAE）
gpt-denoise train  --clean clean_imgs/ --out runs/a      # 合成退化在线生成
gpt-denoise train  --pairs pairs/ --out runs/b           # pairs/noisy + pairs/clean 同名配对
gpt-denoise latent -i in/ -o out/ -w runs/a/latent_residual.pt --alpha auto
```

## 方法

### classical（`gpt_denoise/classical.py`, `spectral.py`）

1. **亮斑**：相对 5×5 中值的残差超过局部尺度 8 倍、且高出周围一圈最亮像素（孤立性判据，排除细线和高光）→ 只替换被标记像素。
2. **光晕**：在边缘附近，把亮度限制在模糊图局部 [min, max] 内（容差随局部对比度增大）。
3. **鱼鳞纹**：64px 分块短时傅里叶变换，抑制弱而窄的频谱峰；只在低频内容弱的分块启用（自然图像频谱在这类分块中不尖锐，误伤小）。
4. **颗粒**：32px 分块 Wiener 收缩，噪声谱从最平坦的 5% 分块估计（可表示有色噪声）；色度通道单独处理。
5. **变化掩膜混合**：只保留明显的局部修改，未受影响区域逐像素不变。

`auto` 只根据测得的噪声和过冲调节颗粒与光晕强度；其余阶段自带门控，在干净内容上接近无操作。

### latent（`gpt_denoise/latent/`）

思路与 [Larryvrh/gpt-image-2-artifact-cleaner](https://github.com/Larryvrh/gpt-image-2-artifact-cleaner) 相同：`decode(z + α·R(z))`。
代码为独立实现（该项目为非商业许可，本仓库未复制其代码或权重），并补充了：

- **训练代码**（原项目未公开）：合成退化在线生成或真实配对、潜空间 L1 + 可选像素 L1、EMA、余弦学习率。
- **输出层零初始化**：未训练网络严格等于无操作。
- **自适应掩膜混合**：以本图 α=0 的 VAE 重建误差为下限，只保留超过它的修改 → 无伪影区域不再被 VAE 轻微改动。
- **自动 α**：渲染若干强度，用无参考伪影分数选取“达到 80% 最大改善的最小 α”。
- **安全加载**：checkpoint 只含张量和普通元数据，用 `weights_only=True` 加载。
- 编码一次、改 α 只重跑解码器（`Restorer.prepare` / `render`）。

## 合成基准

见 [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md)（`python benchmarks/eval_synthetic.py`）。摘要（PSNR dB / SSIM，5 张 skimage 测试图）：

| 情况 | 输入 | classical s=1 | classical auto |
|---|---|---|---|
| 干净图（不伤图检查） | ∞ | 48.8 | 55.3 |
| 颗粒 | 30.78 / 0.742 | 32.64 / 0.816 | 32.43 / 0.803 |
| 鱼鳞纹 | 30.96 / 0.821 | 31.37 / 0.834 | 31.43 / 0.834 |
| 过度锐化 | 32.05 / 0.960 | 33.47 / 0.965 | 32.85 / 0.962 |
| 四种混合 | 26.46 / 0.655 | 28.94 / 0.742 | 28.77 / 0.745 |

## 局限（如实说明）

- 所有数字来自**合成退化**，不是真实 GPT Image 输出；`synth.py` 只是对用户描述的近似。拿到真实样本后需要重新评估和调参。
- 鱼鳞纹去除效果弱（+0.4 dB）。真实图案的统计特性未知，没有针对合成图案过拟合。
- `auto` 的阈值是在测试图上定的启发式，周期性和亮斑计数目前不足以可靠区分干净/退化图，因此只作报告。
- 潜空间模型还没有训练好的权重：本环境无 GPU，也无法访问 HuggingFace。

## 下一步

1. 收集真实 GPT Image 样本（最好有干净参考）→ 用 `benchmarks/` 评估、重调 `AUTO_RANGES`。
2. 在 GPU 上训练潜空间模型：`gpt-denoise train --clean <高质量照片集> --steps 20000`，再用真实配对微调。
3. 对比 classical、latent 和两者串联的效果。

## 测试

```bash
pytest          # 25 个测试；latent 测试用无损 PixelShuffle 编解码器，无需下载
```
