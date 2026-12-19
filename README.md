# AI Infra Lab：Tesla P40 vGPU + RoCE 双虚机实验台

> 在一台家用级主机上，把一张 24 GB Tesla P40 拆成两台虚机各 12 GB，用 25GbE RoCE 把两台虚机点对点直连，然后在这套环境里完成训练、推理和分布式通信的实测。
>
> 这是一份「从硬件到框架」的 AI Infra 学习记录：做了什么、量到了什么、哪些结论被实测推翻、哪些还没做完。

**作者**：林义方（Yifang Lin） · 北京信息科技大学
**时间**：2026-11 — 2026-12 · **版本**：v1.0（对应原始实验手册 v0.4）

---

## 摘要（TL;DR）

| 模块 | 做了什么 | 关键实测结果 |
|---|---|---|
| **RoCE 点对点网络** | ConnectX-4 Lx 双口 PCI 直通给两台 Ubuntu 虚机，25GbE DAC 直连 | `ib_write_bw` **24.49 Gb/s**（25G 线速 ~98%），`ib_write_lat` typical **1.15 µs** |
| **P40 分时 vGPU** | vGPU 16.x 把一张 P40 切成 `2 × P40-12Q`，配 vWS 浮动许可与 DLS | T1–T10 全部通过；挂 vGPU 后 RoCE **24.46 Gb/s**（无退化）；NCCL 吃 128 MB `busbw ≈ 1.7 GB/s` |
| **单卡训练** | PyTorch 2.14.1 + cu126 跑通 Pascal `sm_61`，CIFAR-10 / ResNet-18/50、AMP、batch 扫描、cuDNN 显存剖析 | FP32 矩阵乘 **8.83 TFLOPS**；ResNet-18 4→8 vCPU 吞吐 **5403→8676 img/s（+60%）**；AMP 在 P40 上反而慢 **21%** |
| **单卡推理** | 用 `sm_61` 专用编译选项跑 llama.cpp，Llama 3.1 8B Q4_K_M | GPU **970 / 46.30 t/s** 对 CPU **376 / 6.52 t/s**：预填充 2.6×、生成 **7.1×**；显存 5.2/12 GB |

一句话总结：**这套环境证明了「没有 Tensor Core、没有 MIG、没有 GPUDirect 的老卡，也能把一条完整的 AI Infra 链路打通并量化」，同时暴露了一堆只看教程看不出来的真实约束。**

---

## 1. 为什么做这个项目

想系统学 AI Infra（虚拟化、RDMA、GPU 调度、训练与推理性能），但在没有 A100/H100 集群的条件下，能碰到的东西通常只有「跑个 notebook」。于是我把手边资源压到极限：

- 一张 **Tesla P40（24 GB，Pascal sm_61）**：比前沿卡老两代，但它有 24 GB 显存，且 `vGPU` 最后一个支持分支（16.x）刚好还认它；
- 一张 **ConnectX-4 Lx 25GbE** 双口网卡 + 一根 DAC 线；
- 一台 **16 GB 内存**的自建主机，装 ESXi 8.0.3。

目标不是刷性能，而是把下面每条链路都**亲手搭出来、用数字验收、并写清限制**：

1. 网络：PCI 直通 → RDMA 设备 → GID/RoCE v2 → 带宽/时延 → 抓包看协议；
2. GPU 虚拟化：`vGPU Manager` + 许可系统 → 两块 `P40-12Q` → 时间片调度与隔离；
3. 训练：PyTorch 在 Pascal 上的内核支持、瓶颈定位、混合精度与显存预算；
4. 推理：量化模型、预填充/生成两段性能、显存与上下文的关系；
5. 分布式：NCCL over RoCE 的拓扑、无 GDR 时的数据路径（规划中，见 [路线图](docs/07-roadmap.md)）。

---

## 2. 环境与架构

```
ESXi 8.0.3 宿主机  (2 sockets / 36 cores, 16 GB RAM for the lab)
│
├─ 控制面  vSwitch / VMXNET3 · 192.168.50.0/24
│     ubuntu1  ens34  192.168.50.89   (VMX id 103)
│     ubuntu2  ens34  192.168.50.68   (VMX id 104)
│     dls      192.168.50.169         (NVIDIA License Server, 许可证端口 443/80)
│
├─ 数据面  ConnectX-4 Lx 双口 PCI 直通 · 25GbE DAC 点对点
│     ubuntu1  mlx5_0  192.168.20.11  · GID 3 (RoCE v2) · active_mtu 4096
│     ubuntu2  mlx5_0  192.168.20.12  · GID 3 (RoCE v2) · active_mtu 4096
│
└─ GPU      Tesla P40 24 GB  →  NVIDIA vGPU Manager 535.261.04（不是 PCI 直通）
      P40-12Q (12288 MiB) ──► ubuntu1   guest driver 535.261.03, CUDA 12.9
      P40-12Q (12288 MiB) ──► ubuntu2   guest driver 535.261.03, CUDA 12.9
```

每台虚机：8 vCPU / 16 GB 内存 / 47 GB 根分区 / Ubuntu 24.04.4 LTS / 内核固定 `6.8.0-151-generic`。
GPU 与网卡在虚机内同处 `03:` 总线，`nvidia-smi topo -m` 关系为 **PHB**（经 PCIe 主桥），`gdr=0` —— 没有 GPUDirect RDMA，NCCL 数据必须经主机内存中转。

更细的软硬件清单和设计取舍见 [01 · 架构与环境](docs/01-architecture.md)。

---

## 3. 四个模块与核心结论

### 3.1 ConnectX-4 Lx + ESXi：25GbE RoCE v2 点对点
→ 详细复盘：[02 · RoCE 实验](docs/02-roce.md) · 原始手册：[RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html](docs/manuals/RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html)

- 双 PF PCI 直通，IOMMU/SR-IOV 路径验证；虚机内 `mlx5_0` 为 Ethernet link layer，GID 索引 3 为 `::ffff:192.168.20.x`（RoCE v2）。
- **带宽** 24.49 Gb/s（64 KB、1 QP），5 分钟持续写入无掉速；**时延** typical 1.15 µs / p99 1.34 µs。
- 用 tcpdump + Wireshark 拆开 perftest：控制面 TCP 18515 交换 QP 地址块，数据面 UDP 4791 承载 RoCEv2；实测 10×64 KB 的带宽/消息率数值与抓包解码逐项自洽。
- 负例：把 RoCE 口 `down` 掉，管理网 SSH 仍通 —— 证明控制面与数据面物理隔离。

### 3.2 Tesla P40 分时 vGPU 双虚机
→ 详细复盘：[03 · vGPU 实验](docs/03-vgpu.md) · 原始手册：[P40-vGPU-RoCE-Ubuntu2404-Manual.html](docs/manuals/P40-vGPU-RoCE-Ubuntu2404-Manual.html) · [P40-vGPU-Test-Plan.html](docs/manuals/P40-vGPU-Test-Plan.html)

- vGPU **16.x 是最后一个支持 P40 的分支**（维护已于 2026-07 结束），profile 只能选 `P40-12Q`（两块必须同类型，不能用 8Q+12Q）。
- `T1–T10` 全过：宿主机识别 → 客机驱动 → 12 GB vGPU + Licensed → CUDA `deviceQuery` PASS → RoCE 回归 **24.46 Gb/s** → NCCL all_reduce（8 B–128 MB，`NET/IB`、`mlx5_0`）→ 重启后许可自动恢复。
- 三个必须写进运维守则的坑：ESXi 改虚机配置会把 `.vmx` 里的 `pciPassthru1.vgpu / present / virtualDev` 抹掉；开机必须**先 DLS 后 Linux 虚机**；内核与 DKMS 模块绑定，不能随手 `apt full-upgrade`。
- 明确边界：这是**帧缓冲切分 + 引擎分时**，不是 MIG；并发时总吞吐接近一块 P40，故障隔离弱于 MIG；无 GDR。

### 3.3 单卡训练与性能剖析
→ 详细复盘：[04 · 训练实验](docs/04-training.md) · 代码：[`code/train_cifar.py`](code/train_cifar.py)、[`code/bench_matmul.py`](code/bench_matmul.py)

- 矩阵乘基线：**FP32 8.83 TFLOPS**（达理论 12 TFLOPS 的 74%），**FP16 10.06 TFLOPS** —— 推翻了我「P40 FP16 一定很慢」的预设。
- 瓶颈定位：ResNet-18 吞吐卡在 ~5400 img/s 时，`dmon` 显示 GPU sm 仅 58%，`htop` 显示 4 个 vCPU 全满 → 判定 CPU 瓶颈；升到 8 vCPU 后 **8676 img/s（+60%）**、sm 约 93%。
- AMP 负结论：GPU 成为瓶颈后，ResNet-50 bs=64 上 AMP 平均 **1570 img/s，只有 FP32（1986）的 79%**，显存几乎没省。P40 上默认用 FP32。
- 显存剖析：batch 扫描里看似 4.7 GiB 的固定开销，对照实验证明是 `cudnn.benchmark=True` 试算法的临时工作区；稳态峰值只有 **0.38 GiB**。教训：`max_memory_allocated()` 的峰值 ≠ 部署所需显存。
- nanoGPT（字符级、10.65 M 参数、FP32、2000 步）：**val loss 1.456**，约 230 ms/step；train/val 差 0.38，在小数据集上属预期过拟合。

### 3.4 单卡推理：llama.cpp on Pascal
→ 详细复盘：[05 · 推理实验](docs/05-inference.md) · 脚本：[`code/bench_llama.sh`](code/bench_llama.sh)

- vLLM / SGLang 都要求 `sm ≥ 7.5`，P40 只能用 llama.cpp；CUDA 13 起不再支持 Pascal，统一 CUDA 12.9 + `sm_61`，编译加 `FORCE_MMQ=ON`、`CUDA_F16=OFF`。
- Llama 3.1 8B Instruct Q4_K_M（4.58 GiB）：GPU `pp512 970.33 t/s / tg128 46.30 t/s`；8 vCPU 纯 CPU `375.81 / 6.52 t/s` → 预填充 **2.6×**、生成 **7.1×**。
- 生成受显存带宽约束：46.3 t/s × 4.92 GB 权重 ≈ 228 GB/s，约为 P40 理论带宽的 66%；生成时 `nvidia-smi` 显存 5204/12288 MiB、利用率 ~94%。
- 踩坑：CUDA 12.9 编译的默认压缩内核在 535 驱动上报 `device kernel image is invalid`，设 `GGML_CUDA_COMPRESSION_MODE=none` 解决 —— **工具链新于驱动，能识别设备 ≠ 能执行内核**。

---

## 4. 数据总表

全部原始数值、配置与出处见 [06 · 实验结果汇总](docs/06-results.md)，机器可读版本见 [`results/measurements.csv`](results/measurements.csv)，原始日志见 [`results/logs/`](results/logs/)。

| 类别 | 配置 | 指标 | 结果 |
|---|---|---|---|
| RoCE | ConnectX-4 Lx，64 KB，1 QP | 带宽 | 24.49 Gb/s（≈98% 线速） |
| RoCE | 2 B，1000 次 | 时延 typical / p99 | 1.15 µs / 1.34 µs |
| vGPU | 挂 vGPU 后复测 | RoCE 带宽 | 24.46 Gb/s |
| vGPU | NCCL all_reduce，128 MB，2 rank | busbw | ≈1.7 GB/s（无 GDR） |
| 训练 | 4096² matmul | FP32 / FP16 | 8.83 / 10.06 TFLOPS |
| 训练 | ResNet-18 bs128，4→8 vCPU | 吞吐 | 5403→8676 img/s（+60%） |
| 训练 | ResNet-50 bs64，FP32 / AMP | 吞吐 | 1986 / 1570 img/s |
| 训练 | ResNet-50 bs64 | 稳态峰值显存 | 0.38 GiB（预热期 5.19 GiB） |
| 训练 | nanoGPT 10.65 M，2000 步 | val loss | 1.456 |
| 推理 | Llama 3.1 8B Q4_K_M，GPU | pp512 / tg128 | 970.33 / 46.30 t/s |
| 推理 | 同上，8 vCPU 纯 CPU | pp512 / tg128 | 375.81 / 6.52 t/s |

---

## 5. 工程方法与复盘

**我认为比数字更有价值的部分**（每篇文档末尾都有对应条目）：

1. **先定义通过标准，再动手**：每步都写「通过长什么样」，不通过就停下来找原因，不硬往下走。
2. **先定位瓶颈再优化**：GPU 利用率低不等于 GPU 不行，要看 CPU、数据加载、通信占比；一次 `dmon` + `htop` 省掉几小时瞎调参。
3. **对照实验优先于直觉**：AMP 在 P40 上更慢、cuDNN benchmark 占 4.7 GiB、sm_60 代码可跑在 sm_61 上 —— 这些都是先有预设、再被数据纠正的。
4. **负结果照实记录**：AMP 负收益、无 GDR、vGPU 维护已 EOL、抓包丢包但网络没丢，都写进手册，而不是只留漂亮数字。
5. **把错误认识显式列出来**：手册里专门有「今天更正过的说法」小节，共修正 7 处此前的错误结论。

完整方法论与科研态度见 [08 · 方法与复盘](docs/08-takeaways.md)。

---

## 6. 仓库结构

```
ai-infra-lab/
├── README.md                  ← 你在这里
├── docs/
│   ├── 01-architecture.md     环境、拓扑、软硬件清单与设计取舍
│   ├── 02-roce.md             RoCE 点对点实验复盘
│   ├── 03-vgpu.md             P40 分时 vGPU 实验复盘 + T1–T10
│   ├── 04-training.md         单卡训练 / AMP / 显存剖析 / nanoGPT
│   ├── 05-inference.md        llama.cpp 在 sm_61 上的推理与测速
│   ├── 06-results.md          全部实测数据与出处
│   ├── 07-roadmap.md          已完成 / 未完成 / 下一步
│   ├── 08-takeaways.md        方法与踩坑复盘
│   └── manuals/               4 份完整原始实验手册（HTML，保留原貌）
├── code/
│   ├── check_torch.py         PyTorch + CUDA + sm_61 可用性验证
│   ├── check_kernels.py       卷积 / 反向 / FP16 / cuDNN 验证
│   ├── bench_matmul.py        FP32 / FP16 矩阵乘算力基准
│   ├── train_cifar.py         CIFAR-10 单卡/分布式训练基准脚本
│   ├── bench_llama.sh         llama.cpp GPU vs CPU 标准测速
│   ├── bench_roce.sh          perftest 带宽 / 时延一键测试
│   └── verify_vgpu.sh         vGPU / 许可 / CUDA 状态检查
├── results/
│   ├── measurements.csv       机器可读数据总表
│   └── logs/                  原始终端输出（按日期与机器标注）
├── mkdocs.yml                 文档站配置（GitHub Pages）
└── .github/workflows/pages.yml
```

---

## 7. 本地查看与复现

**在线文档站**：启用 GitHub Pages 后自动发布（见 [`.github/workflows/pages.yml`](.github/workflows/pages.yml)）。

```bash
# 本地构建文档站
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
mkdocs serve          # http://127.0.0.1:8000

# 只复制脚本到实验机运行（路径按实际修改）
python code/check_torch.py
python code/check_kernels.py
python code/bench_matmul.py
python code/train_cifar.py --epochs 4
bash code/bench_roce.sh server   # 另一台：HOST=192.168.20.11 bash code/bench_roce.sh client
bash code/bench_llama.sh ~/models/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf
```

> 脚本里的设备名、IP、模型路径来自本实验环境（Ubuntu 24.04，`mlx5_0` → `rocep3s0`），换机器请按实际修改；所有命令都在 `manuals/` 的原始手册里有完整上下文。

---

## 8. 诚实边界

- **状态**：阶段 0、1 与阶段 2 的 2.1–2.3 已实测；阶段 2 的上下文/HTTP 服务、阶段 3 双节点 DDP、阶段 4 RPC 分布式推理、阶段 5 平台化**尚未完成**，未测的命令在手册里都标了「待验证」。详见 [07 · 路线图](docs/07-roadmap.md)。
- **环境性质**：P40 的 vGPU 维护已于 2026-07 结束，本方案是**实验室路径**，不是可支持的生产设计；P40 无 MIG、无 NVLink、vGPU 下无 GDR。
- **数据口径**：所有数字为单台自建主机上的实测（2026-11 至 2026-12）；受 vGPU 时间片、其他虚机负载影响会有小幅波动，不代表硬件上限。
- **参考来源**：以本仓库 `docs/manuals/` 中带时间戳的实测日志为准；理论峰值等标注「理论/凭记忆」的条目未单独核实。

---

## Abstract (EN)

This repository documents a hands-on AI infrastructure lab built on a single self-hosted ESXi 8.0.3 host. A 24 GB Tesla P40 is time-sliced through NVIDIA vGPU 16.11 into two `P40-12Q` instances, and two Ubuntu VMs are connected by PCI-passthrough ConnectX-4 Lx 25GbE RoCE v2. Measured results: RDMA Write 24.49 Gb/s (~98% line rate) and 1.15 µs typical latency; 10/10 vGPU acceptance checks passed with no RoCE regression (24.46 Gb/s); PyTorch 2.14.1 on Pascal `sm_61` reaches 8.83 TFLOPS FP32, +60% training throughput after removing a CPU bottleneck, and shows AMP is 21% *slower*; llama.cpp with Llama 3.1 8B Q4_K_M reaches 970/46.3 tokens/s on GPU vs 376/6.5 tokens/s on 8 vCPU. Every number comes from recorded logs; unfinished stages (multi-node DDP, RPC distributed inference) are explicitly marked as pending.

---

## 致谢与许可

- llama.cpp（ggml-org）、nanoGPT（Karpathy）、NVIDIA CUDA Samples、perftest / nccl-tests 等开源工具。
- 代码与文档采用 [MIT License](LICENSE)。原始 HTML 手册保留原貌，仅作学习记录。

**联系**：林义方 · 2023011373@bistu.edu.cn
