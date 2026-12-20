# 06 · 实验结果汇总

本页汇总全部实测数据与出处。机器可读版：[`results/measurements.csv`](../results/measurements.csv)；Lab Manual 原始终端输出：[`results/lab-manual/`](../results/lab-manual/)；完整上下文见 `docs/manuals/` 的四份原始手册。

> 口径：单台自建主机（ESXi 8.0.3 + Tesla P40 + ConnectX-4 Lx），2026-11 至 2026-12 实测。vGPU 为时间片共享，其他虚机并发或宿主负载会带来小幅波动。未标注的「理论值」未单独核实。

## 1. 网络：ConnectX-4 Lx 25GbE RoCE v2（Ubuntu 26.04，2026-11）

| 项目 | 配置 | 指标 | 结果 |
|---|---|---|---|
| RDMA Write 带宽 | 64 KB，1 QP，`-x 3` | 平均带宽 | **24.49 Gb/s**（≈25G 线速 98%） |
| 持续写入 | `-D 300`，5 分钟 | 平均带宽 | **24.49 Gb/s**，无掉速 |
| RDMA Write 时延 | 2 B，1000 次 | typical / avg / p99 / max | **1.15** / 1.17 / 1.34 / 8.17 µs |
| 挂 vGPU 后复测 | 24.04 客机，同卡同口 | 平均带宽 | **24.46 Gb/s**（vs 24.49，-0.1%） |
| Guest 重启后复测 | 设备名 `mlx5_0`→`rocep3s0` | 平均带宽 | **24.50 Gb/s** |
| 控制面隔离负例 | 数据口 `down` | SSH | 仍然可登录（通过） |

## 2. 虚拟化：P40 分时 vGPU（Ubuntu 24.04，2026-11/12）

| 项目 | 配置 | 结果 |
|---|---|---|
| vGPU profile | `2 × P40-12Q`（vGPU 16.11，vGPU Manager 535.261.04） | 每台 12288 MiB，客机驱动 535.261.03，Licensed |
| 验收清单 | 手册版 T1–T10 | **全部通过**（11-24 至 12-10） |
| CUDA 样例 | `deviceQuery` | Result = PASS，CC 6.1，Driver 12.2 / Runtime 12.9 |
| NCCL all_reduce | 2 rank，8 B–128 MB，`NCCL_NET_GDR_LEVEL=0` | 全部完成，`NET/IB`，`mlx5_0:1/RoCE`，`Out of bounds values: 0 OK` |
| NCCL 带宽 | 128 MB | busbw ≈ **1.7 GB/s**（≈25G 线速 3.1 GB/s 的一半多，无 GDR） |
| NCCL 小消息延迟 | 几 KB | ≈ 2.2 ms（控制路径 + 主机中转） |
| 拓扑 | `nvidia-smi topo -m` / NCCL XML | GPU↔NIC = **PHB**；`gdr=0`；网卡 25000 Mb/s |

## 3. 训练：PyTorch on Pascal（PyTorch 2.14.1+cu126）

| 项目 | 配置 | 指标 | 结果 |
|---|---|---|---|
| 矩阵乘 4096² | FP32 | TFLOPS | **8.83**（15.6 ms/iter；理论 12 的 74%） |
| 矩阵乘 4096² | FP16 | TFLOPS | **10.06**（13.7 ms/iter） |
| ResNet-18 CIFAR-10 | bs=128，4 vCPU，FP32 | 吞吐 | ≈5403 img/s（5356/5534/5319）；峰值 3.07 GiB；sm 58.2% |
| ResNet-18 | bs=128，4 vCPU，AMP | 吞吐 | ≈5634 img/s（被 CPU 瓶颈掩盖，无结论） |
| ResNet-18 | bs=128，8 vCPU，FP32 | 吞吐 | **≈8676 img/s**（8447/8817/8764，**+60%**）；sm ≈93% |
| ResNet-50 | bs=64，8 vCPU，FP32 | 吞吐 / 峰值 | **≈1986 img/s** / 5.19 GiB |
| ResNet-50 | bs=64，8 vCPU，AMP | 吞吐 / 峰值 | **≈1570 img/s**（79%）/ 5.15 GiB |
| Batch 扫描（FP32） | bs=16/32/64/128，1 epoch | 吞吐 | 473 / 884 / 1622 / 2817 img/s |
| Batch 扫描（AMP） | bs=16/32/64/128，1 epoch | 吞吐 | 346 / 612 / 971 / 1399 img/s |
| cuDNN benchmark | bs=64，ResNet-50 | 稳态峰值显存 | **0.38 GiB**（epoch 0 预热 5.19 GiB） |
| nanoGPT | 字符级，10.65 M，FP32，2000 步 | val loss | **1.456**（train 1.075；≈230 ms/step；过拟合差 0.38） |

## 4. 推理：llama.cpp（Llama 3.1 8B Instruct Q4_K_M，4.58 GiB）

| 设备 | 测试 | 吞吐 |
|---|---|---|
| GPU（`-ngl 99`，GRID P40-12Q） | pp512 预填充 | **970.33 ± 1.58 t/s** |
| GPU | tg128 生成 | **46.30 ± 0.02 t/s** |
| CPU（`-ngl 0`，8 vCPU） | pp512 预填充 | 375.81 ± 2.29 t/s |
| CPU | tg128 生成 | 6.52 ± 0.03 t/s |
| GPU / CPU | 预填充 / 生成 | **2.6× / 7.1×** |

生成时资源：显存 5204 / 12288 MiB，GPU 利用率 ≈94%。生成吞吐 ≈ 228 GB/s 有效权重带宽（46.3 t/s × 4.92 GB），约为 P40 理论带宽 346 GB/s 的 66%。

## 5. 数据可信度说明

| 等级 | 条目 | 依据 |
|---|---|---|
| 多次重复 / 长时验证 | RoCE 带宽（5 分钟）、稳态训练吞吐（epoch 1–3）、NCCL、llama-bench（自带多次取均值与误差） | Lab Manual 原始输出 |
| 单次测量（方向可信，绝对值有波动） | batch 扫描（每格 1 epoch 含预热）、benchmark 开关对照 | Lab Manual 原始输出；存在一处方向矛盾，已在 [04](04-training.md) 标出，未下定论 |
| 仅架构语义、未实测 | vGPU 双机并发总吞吐 ≈ 单卡、vGPU 故障隔离程度、P40 PCIe/NUMA 细节 | 明确列为未完成项 |
| 理论 / 未核实 | P40 理论 FP32 12 TFLOPS、显存带宽 346 GB/s、ESXi vNUMA 默认阈值 | 文中已标注 |
