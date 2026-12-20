# 01 · 架构与环境

本页记录实验台的物理/虚拟拓扑、软硬件版本和关键设计取舍。所有版本号来自 2026-11 至 2026-12 的实测记录，原始出处见各篇手册与 `results/lab-manual/`。

## 1. 设计目标

| 目标 | 约束 | 选择 |
|---|---|---|
| 一张 P40 同时服务两台虚机 | P40 无 MIG；预算内不买第二张卡 | NVIDIA vGPU 16.x，`2 × P40-12Q` 时间片 |
| 两台虚机之间有真实 RDMA 网络 | 只有一张双口 ConnectX-4 Lx | 双 PF PCI 直通 + 25GbE DAC 点对点 |
| 管理面与数据面分离 | 避免 SSH/许可流量抢占数据口 | 控制面 VMXNET3 `192.168.50.0/24`；数据面 `192.168.20.0/24` |
| 能复现、能验收 | 学习用途，不追求生产 SLA | 每步写通过标准；记录负结果与未测项 |

## 2. 硬件清单

| 部件 | 型号 / 规格 | 说明 |
|---|---|---|
| GPU | Tesla P40 24 GB，Pascal `sm_61` | 无 Tensor Core、无 NVLink、不支持 bf16；vGPU 16.x 是最后支持分支 |
| 网卡 | ConnectX-4 Lx MT27710（`15b3:1015`），双口 25GbE | Lenovo OEM 版：PSID `LNV2420110034`，Part `01GR252_Ax`，FW `14.30.1004`；无匹配通用镜像，**未刷固件** |
| 线缆 | SFP28 DAC 一根，Port0 ↔ Port1 | 链路自动协商到 25G |
| 主机 | 2 sockets / 36 cores，16 GB 内存分配给实验虚机 | 被动散热 P40，机箱风道需对着 GPU |
| 虚拟化 | VMware ESXi 8.0.3（`192.168.50.250`） | vSphere Foundation / Enterprise Plus 才有 vGPU 类型 |

## 3. 拓扑

```text
                         ┌──────────────────────────────────────────────┐
                         │              ESXi 8.0.3 宿主机                 │
                         │                                              │
 管理/许可流量           │   vSwitch ── VMXNET3 (ens34)                  │
 192.168.50.0/24 ────────┼──► ubuntu1 192.168.50.89   (Vmid 103)        │
                         │    ubuntu2 192.168.50.68   (Vmid 104)        │
                         │    dls     192.168.50.169  (License Server)  │
                         │                                              │
 RDMA 数据流量            │   ConnectX-4 Lx  port0 ── PCI 直通 ──► ubuntu1 │
 25GbE 点对点 DAC ───────┼──► port1 ── PCI 直通 ──► ubuntu2              │
 192.168.20.0/24         │     ubuntu1 mlx5_0 192.168.20.11              │
                         │     ubuntu2 mlx5_0 192.168.20.12              │
                         │                                              │
                         │   Tesla P40 (02:00.0)                        │
                         │     └─ NVIDIA vGPU Manager 535.261.04         │
                         │          ├─ P40-12Q ──► ubuntu1 (03:01.0)     │
                         │          └─ P40-12Q ──► ubuntu2 (03:01.0)     │
                         └──────────────────────────────────────────────┘
```

> 虚机内看到的 `PHB` 拓扑是 ESXi 的呈现方式（GPU 与网卡被放在同一条虚拟总线 `03:` 下），**不代表物理机 PCIe 布局**；NCCL 的 `gdr=0` 是真实限制，因为 vGPU 不支持 GPUDirect RDMA。

## 4. 两阶段的操作系统路线

| 阶段 | 客机系统 | 内核 | 用途 |
|---|---|---|---|
| RoCE 先行实验 | Ubuntu 26.04.1 LTS | `7.0.0-44-generic` | 验证 PCI 直通、RDMA、25G 线速与抓包 |
| vGPU 叠加实验 | Ubuntu 24.04.4 LTS | `6.8.0-151-generic`（GA，固定不升级） | 在 vGPU 16.8+ 支持矩阵内；配套 DOCA 3.6.0 / mlx5、CUDA 12.9 |

路线选择原因：26.04 不在 vGPU 16.x 支持列表中，先试后回退 24.04 是测试方案里写死的判定规则（驱动编译失败、许可异常、CUDA 样例失败、RoCE 回归任一出现即回退）。

## 5. 软件栈

| 层 | 组件 | 版本 |
|---|---|---|
| GPU 虚拟化 | NVIDIA vGPU Manager（ESXi）/ Guest Driver | `535.261.04` / `535.261.03`（CUDA 12.2 驱动上限） |
| 许可 | NVIDIA License System（DLS），vWS 浮动许可 ×2 | `192.168.50.169:443/80`，租期 24 h 自动续期 |
| CUDA | 系统 CUDA Toolkit | 12.9（Pascal 最后可用 12.x；13.0 起不支持 Pascal） |
| 训练框架 | PyTorch + torchvision（wheel 自带 cuDNN 9.10.2 / NCCL 2.29.3） | `2.14.1+cu126` / `0.29.1` |
| 推理引擎 | llama.cpp（CUDA 后端，`sm_61`） | 2026-12 版本 |
| RDMA | perftest、nccl-tests、rdma-core / DOCA | 系统源版本 |
| 监控/抓包 | nvidia-smi（dmon）、htop、tcpdump、Wireshark | — |

**两套 NCCL 的区别**：系统 apt 装的 NCCL 2.32.7 给 `nccl-tests` 用；PyTorch wheel 里自带 NCCL 2.29.3。两者互不影响，排查版本问题时必须说清是哪一套。

## 6. 存储与资源规划

| 资源 | 初始 | 调整后 | 做法 |
|---|---|---|---|
| 根分区 | 23 GB（LVM 只分了一半） | 47 GB | `lvextend -r -l +100%FREE`，在线扩容 |
| 内存 | 10 GB | 16 GB | ESXi 保持 *Reserve all guest memory*（vGPU 要求） |
| vCPU | 4 | 8（1 socket × 8 cores） | 先证明 CPU 瓶颈再改（见训练实验） |

## 7. 关键的操作性约束

1. **vGPU 参数在 `.vmx` 里**：`pciPassthru1.present = "TRUE"`、`pciPassthru1.vgpu = "grid_p40-12q"`、`pciPassthru1.virtualDev = "vmiop"`。每次在 Host Client 改虚机配置后，这三行可能被清掉（实验中发生 3 次），开机前必须 `grep -i pciPassthru1 *.vmx` 检查。
2. **开机顺序**：先 DLS，等 `curl -k -I https://192.168.50.169/` 返回 200，再开 Linux 虚机；验证过隔夜关机后许可自动恢复（T10）。
3. **不要升级内核**：536 驱动与网卡 DKMS 都针对 `6.8.0-151` 编译；禁止随手 `apt full-upgrade`。
4. **禁用 nouveau**：挂 vGPU 之前完成，否则客机驱动冲突。
5. **管理网写死**：SSH 与许可流量不得走数据口，避免把数据面 `down` 掉后失联。
6. **无 GDR**：vGPU 无 GPUDirect RDMA，网卡不能直连显存，NCCL 必须走主机内存中转（`NCCL_NET_GDR_LEVEL=0`）。
