# AI Infra Lab

**Tesla P40 vGPU + RoCE 双虚机实验台**  
从 PCI 直通、25GbE RDMA、GPU 虚拟化，到 PyTorch 训练与 llama.cpp 推理 —— 一份带实测数字的 AI Infra 学习记录。

**作者**：林义方（Yifang Lin）· 北京信息科技大学 · 2026-11 — 2026-12

---

## 这套环境长什么样

```text
ESXi 8.0.3 宿主机
├─ 控制面  VMXNET3   192.168.50.0/24   ubuntu1 .89 │ ubuntu2 .68 │ dls .169
├─ 数据面  ConnectX-4 Lx 25GbE DAC 点对点
│           ubuntu1 mlx5_0 192.168.20.11 ↔ ubuntu2 mlx5_0 192.168.20.12
└─ GPU      Tesla P40 24 GB → vGPU Manager 535.261.04
              ├─ P40-12Q ──► ubuntu1（12 GB，CUDA 12.9，Licensed）
              └─ P40-12Q ──► ubuntu2（12 GB，CUDA 12.9，Licensed）
```

每台虚机：8 vCPU / 16 GB / 47 GB / Ubuntu 24.04.4 / 内核 6.8.0-151。

## 关键结果

| 模块 | 指标 | 实测 |
|---|---|---|
| RoCE v2 | `ib_write_bw` 64 KB 1 QP | **24.49 Gb/s**（25G 线速 ≈98%） |
| RoCE v2 | `ib_write_lat` 2 B | **1.15 µs** typical（p99 1.34 µs） |
| vGPU | 挂 vGPU 后 RoCE 复测 | **24.46 Gb/s**（无退化），T1–T10 全过 |
| vGPU | NCCL all_reduce 128 MB | busbw ≈ **1.7 GB/s**（无 GDR，仅连通性） |
| 训练 | 4096² matmul FP32 / FP16 | **8.83 / 10.06 TFLOPS** |
| 训练 | ResNet-18 4→8 vCPU | 5403 → **8676 img/s（+60%）** |
| 训练 | ResNet-50 FP32 vs AMP | **1986 vs 1570 img/s**（AMP 慢 21%） |
| 训练 | 稳态峰值显存（bs=64） | **0.38 GiB**（预热期 5.19 GiB 是 cuDNN 工作区） |
| 训练 | nanoGPT 字符级 2000 步 | val loss **1.456** |
| 推理 | Llama 3.1 8B Q4_K_M，GPU | **970.33 / 46.30 t/s**（pp512 / tg128） |
| 推理 | 同上，8 vCPU CPU | 375.81 / 6.52 t/s → GPU 快 2.6× / 7.1× |

## 导航

- [01 · 架构与环境](01-architecture.md) —— 硬件、拓扑、版本与设计取舍
- [02 · RoCE 点对点](02-roce.md) —— 25GbE RDMA、perftest、抓包对账
- [03 · P40 分时 vGPU](03-vgpu.md) —— 2×P40-12Q、许可、T1–T10、NCCL 拓扑
- [04 · 单卡训练](04-training.md) —— 瓶颈定位、AMP、显存剖析、nanoGPT
- [05 · 单卡推理](05-inference.md) —— llama.cpp on sm_61、量化、带宽分析
- [06 · 结果汇总](06-results.md) —— 全部数据与可信度分级
- [07 · 路线图](07-roadmap.md) —— 已完成 / 未完成 / 下一步设计
- [08 · 方法与复盘](08-takeaways.md) —— 方法、被推翻的预设、硬教训
- [原始手册](manuals/README.md) —— 四份完整 HTML 实验手册（保留原貌）

## 说明

- 全部数字来自单台自建主机实测（2026-11 至 2026-12），Lab Manual 原始终端输出在 `results/lab-manual/`。
- 阶段 0、1 与阶段 2 的前半已实测；双节点 DDP、RPC 分布式推理等**尚未完成**，未测项均在路线图中标明。
- P40 的 vGPU 维护已于 2026-07 结束，本项目是**实验室学习路径**，不是生产方案。
