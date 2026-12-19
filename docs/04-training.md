# 04 · 单卡训练与性能剖析

> 原始手册：[P40-AI-Training-Inference-Lab-Guide.html](manuals/P40-AI-Training-Inference-Lab-Guide.html) 阶段 0–1 · 脚本：[`code/train_cifar.py`](../code/train_cifar.py) · 实测于 2026-12-09 至 12-11

## 1. 先把地基打平（阶段 0）

| 项目 | 初始 | 调整后 | 方法 |
|---|---|---|---|
| 根分区 | 23 GB（LVM 只用了卷组一半） | 47 GB | `sudo lvextend -r -l +100%FREE /dev/ubuntu-vg/ubuntu-lv`，VFree 23.47 GB 全部并入 |
| 内存 | 10 GB | 16 GB | ESXi 设 `memSize=16384` 且保持全部预留 |
| vCPU | 4 | 8（1 socket × 8 cores） | 先确认瓶颈再加（见 §3） |
| Python | — | venv（Ubuntu 24.04 系统 Python 受 PEP 668 保护） | `python3 -m venv ~/venv` |
| PyTorch | — | `2.14.1+cu126` / torchvision `0.29.1` | wheel 自带 cuDNN 9.10.2、NCCL 2.29.3 |

**Pascal 兼容性实测**（`code/check_torch.py`）：

```
torch 2.14.1+cu126 cuda 12.6
available: True
device: GRID P40-12Q (6, 1)
arch list: ['sm_50', 'sm_60', 'sm_70', 'sm_75', 'sm_80', 'sm_86', 'sm_90']
nccl: (2, 29, 3)
matmul ok: (4096, 4096)
```

`arch list` 里没有 `sm_61`，但有 `sm_60`：CUDA 二进制兼容规则允许同一大版本内低小版本代码跑在高小版本卡上。**通过标准从「必须有 sm_61」修正为「以 matmul 真正算出结果为准」** —— 这是本项目第一个被实测纠正的预设。

`code/check_kernels.py` 补验了卷积 + 反向传播 + FP16 matmul + cuDNN（9.10.2），全部通过，说明不只是 cuBLAS 能跑。

## 2. 算力基线：FP32 与 FP16

`code/bench_matmul.py`，4096×4096，预热 3 次、计时 20 次：

| dtype | ms/iter | TFLOPS | 备注 |
|---|---|---|---|
| FP32 | 15.6 | **8.83** | 理论峰值 12 TFLOPS 的 74% |
| FP16 | 13.7 | **10.06** | 推翻「P40 FP16 一定很慢」的预设（cuBLAS 走了别的路径，未核实） |

这个结果决定了后续的态度：混合精度有没有收益，不靠架构猜测，交给训练实测（§4）。

## 3. 瓶颈定位：GPU 利用率低，先看 CPU

**现象**：ResNet-18、bs=128、4 vCPU，epoch 1–3 只有 ~5400 img/s（5356/5534/5319），远低于预期。

**诊断**（同一时间窗内三处采样）：
- `nvidia-smi dmon`：GPU `sm` 平均只有 **58.2%**，显存占用与 3.07 GiB 峰值一致 → 采样有效；
- `htop`：4 个 vCPU 的核占用 **75%–98%**，满载；
- 结论：**CPU 瓶颈**（数据加载/预处理供不上），不是 GPU 算力不足。

**处理**：vCPU 4 → 8，`--workers` 3 → 6（1 主进程 + 6 数据加载 + 1 系统）。选择 8 而非更多的原因：网卡与 P40 同在 NUMA 节点 0（`.vmx` 中 `pciPassthru0.pxm = "0"`），一个插槽 18 核，8 vCPU 可全放在同一节点；且 8 是经验上避开 vNUMA 的边界（未核实）。

| 配置 | epoch 1–3（img/s） | 平均 | GPU sm | CPU |
|---|---|---|---|---|
| 4 vCPU，workers 3 | 5356 / 5534 / 5319 | ≈5403 | 58.2% | 4 核 75–98%，满载 |
| 8 vCPU，workers 6 | 8447 / 8817 / 8764 | **8676** | ≈93% | — |

**吞吐 +60%，瓶颈从 CPU 转到 GPU。** 注意：vCPU 与 workers 同时改，两者各自贡献未拆分 —— 这是实验设计上的一个不够干净之处，如实记录。

## 4. 混合精度在 P40 上是负收益

| 模型 | 配置 | FP32 | AMP | AMP/FP32 |
|---|---|---|---|---|
| ResNet-18 | bs=128，4 vCPU | ≈5403 img/s | ≈5634 img/s | ~1.04（被 CPU 瓶颈掩盖，无结论） |
| ResNet-50 | bs=64，8 vCPU，稳态 | **1986 img/s**，峰值 5.19 GiB | **1570 img/s**，峰值 5.15 GiB | **0.79（慢 21%）** |

- AMP 几乎不省显存（5.15 vs 5.19 GiB）。
- 先做了 ResNet-18 的对比，发现差异在噪声内，回头查瓶颈才发现是 CPU 限制；升 vCPU 后改用更大的 ResNet-50 才得到干净结论。
- **结论：P40 + PyTorch 训练默认 FP32。** 这与「AMP 总能提速」的通用经验相反，原因是 Pascal 没有 Tensor Core、FP16 专用指令速率低。

## 5. Batch size 扫描与一次显存“破案”

ResNet-50，8 vCPU，每配置 1 个 epoch（含 cuDNN 预热），ubuntu2：

| bs | FP32 img/s | FP32 峰值 | AMP img/s | AMP 峰值 | AMP/FP32 |
|---|---|---|---|---|---|
| 16 | 473 | 4.76 GiB | 346 | 4.75 GiB | 0.73 |
| 32 | 884 | 4.82 GiB | 612 | 4.79 GiB | 0.69 |
| 64 | 1622 | 5.19 GiB | 971 | 5.15 GiB | 0.60 |
| 128 | 2817 | 5.95 GiB | 1399 | 5.87 GiB | 0.50 |

**反直觉点**：bs=16 就占 4.76 GiB，而参数+梯度+动量只有约 0.3 GiB；bs 从 16 到 128 只增加 1.2 GiB（每样本约 11 MiB）。

**对照实验**（把 `cudnn.benchmark` 改为 `False`，bs=32/128）：

| bs | 模式 | benchmark 开：峰值 / img/s | benchmark 关：峰值 / img/s |
|---|---|---|---|
| 32 | FP32 | 4.82 GiB / 884 | **0.38 GiB** / 897 |
| 32 | AMP | 4.79 GiB / 612 | **0.37 GiB** / 746 |
| 128 | FP32 | 5.95 GiB / 2817 | **0.47 GiB** / 1195 |
| 128 | AMP | 5.87 GiB / 1399 | **0.42 GiB** / 2028 |

**结论 1（可信）**：约 4.4 GiB 的固定显存来自 `cudnn.benchmark=True` 试算法时申请的临时工作区。关掉后峰值只剩 0.4–0.5 GiB，与理论估算吻合；去掉工作区后 AMP 每样本显存斜率约为 FP32 的一半（0.5 vs 0.9 MiB），符合 FP16 激活占一半空间。
**结论 2（矛盾，未定论）**：吞吐方向不一致 —— bs=128 FP32 开关 benchmark 从 2817 掉到 1195，AMP 反而从 1399 升到 2028。每格只跑 1 个 epoch，不能下「启发式选得差」的结论。要定论需多 epoch 取稳态、严格同条件重测。

**稳态峰值实验**（每 epoch 开头 `reset_peak_memory_stats()`，ResNet-50 bs=64）：

```
epoch 0  loss 3.471  time 29.5s  global 1693 img/s  peak mem 5.19 GiB
epoch 1  loss 1.894  time 26.4s  global 1893 img/s  peak mem 0.38 GiB
epoch 2  loss 1.726  time 27.1s  global 1845 img/s  peak mem 0.38 GiB
```

大工作区只在预热试算法时出现；稳态峰值 **0.38 GiB**，且速度没有下降。
**工程教训**：`torch.cuda.max_memory_allocated()` 的峰值不等于部署所需显存；判断模型能否装进 12 GB，应关闭 benchmark 或看稳态峰值。

## 6. nanoGPT：训练一个小语言模型

字符级 Shakespeare，约 10.65 M 参数，FP32，显式 `--compile=False --dtype=float32`（P40 无 bf16、不冒 Triton 风险），2000 步：

| 步数 | train loss | val loss |
|---|---|---|
| 0 | 4.287 | 4.282 |
| 2000 | 1.075 | **1.456** |

- 稳态约 230 ms/step，2000 步约 7.7 分钟，约 7.1 万字符/秒。
- train–val 差 0.38：数据集仅约 1.1 M 字符、模型 10.65 M 参数，属配置预期的过拟合（nanoGPT 源码注释亦说明）；模型选择以 val loss 为准。
- 通过标准「val loss 降到 1.5 左右」达成；生成 10 段莎士比亚风格英文。
- 踩坑：tmux 终端误关导致 step 500/1000/1500 的评估行丢失（`ckpt.pt` 仍在）；此后训练输出一律 `tee` 到文件。

## 7. 经验

1. 瓶颈诊断优先级：先看数据供给与 CPU，再看 GPU 算力；一次 dmon + htop 比反复调参便宜得多。
2. 混合精度不是免费午餐：是否收益取决于架构（Tensor Core）与瓶颈位置，必须实测。
3. 显存读数要问「这是稳态还是预热」；benchmark 工作区可以比模型本身大 10 倍。
4. 每改一次虚机配置都要检查 `.vmx` 中 vGPU 三行；每台机器独立做基线（两台的 ResNet-18 基线差约 5%）。
5. 变量尽量单独改：vCPU 与 workers 同改、AMP 首轮被 CPU 掩盖，都是可以做得更干净的地方。
