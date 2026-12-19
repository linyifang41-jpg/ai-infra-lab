# 03 · Tesla P40 分时 vGPU 双虚机

> 原始手册：[P40-vGPU-RoCE-Ubuntu2404-Manual.html](manuals/P40-vGPU-RoCE-Ubuntu2404-Manual.html)（部署与验收）· [P40-vGPU-Test-Plan.html](manuals/P40-vGPU-Test-Plan.html)（测试方案） · 实测于 2026-11-24 至 12-10

## 1. 目标与选型

在已有 ESXi + ConnectX-4 RoCE 点对点环境上，用 **NVIDIA vGPU 16.11** 把一张 P40（24 GB）切成两个 **P40-12Q** 分别给 VM-A / VM-B，并证明叠加 vGPU 后 RoCE 数据面没有退化。

这是**帧缓冲切分 + 引擎分时**，不是 MIG（P40 是 Pascal，硬件没有 MIG）。

| 决策 | 取值 | 理由 |
|---|---|---|
| vGPU 分支 | 16.11（最后支持 P40 的分支，维护已于 2026-07 结束） | P40 不在 17/19 支持列表 |
| Profile | `P40-12Q × 2` | 24 GB 对半；Q 系列才有 CUDA；同一卡上两块 profile 类型必须一致（不能 8Q + 12Q） |
| 许可 | vWS（RTX Virtual Workstation）浮动许可 × 2，DLS 3.1.10 在 `192.168.50.169` | Q 系列软件强制许可；无许可约 20 分钟后降级，CUDA 会停 |
| 客机系统 | Ubuntu 24.04.4 LTS，GA 内核 `6.8.0-151-generic` | vGPU 16.x 官方支持 24.04；26.04（内核 7.0）实测客机驱动编译失败，按测试方案判定规则回退 24.04 |
| 客机驱动 | `NVIDIA-Linux-x86_64-535.261.03-grid.run`（DKMS） | 必须先禁用 nouveau 再挂 vGPU |
| CUDA | 12.9（只装 Toolkit，**取消勾选 Driver**） | Pascal 最后可用的 12.x；不能覆盖 GRID 驱动 |
| 网卡驱动 | DOCA-Host 3.6 `doca-networking`（24.04） | CX-4 Lx 最后支持版本（DOCA 4.0 起不再支持） |
| 宿主 vGPU Manager | `535.261.04` + GPU 管理守护进程 `535.230.02` | 从 ESXi PCI Passthrough 列表移除 P40，交给 NVIDIA VIB 认领 |

## 2. 部署路径

```
1. 下载 ISO（Ubuntu 24.04.4）并原地重装两台虚机，GA 内核，不装 HWE
2. base 工具 + 双平面网络（netplan：ens34 管理 / ens64npX 数据）
3. 安装 DOCA 3.6 doca-networking，DKMS 编译，验证 mlx5_0 PORT_ACTIVE
4. 客机驱动 535.261.03：禁用 nouveau → DKMS 安装
5. .vmx 写 pciPassthru1：present / vgpu="grid_p40-12q" / virtualDev="vmiop"
   （GUI 的 PCI 设备下拉框没有 vGPU 选项；内存必须全部预留）
6. 开机顺序：先 DLS → ubuntu1 → ubuntu2，检查 Licensed
7. CUDA 12.9 Toolkit（不装驱动），编译并运行 deviceQuery
8. NCCL 2.32.7+cuda12.9 + OpenMPI + nccl-tests，两机 all_reduce
```

**许可**：评估授权 RTX vWS-5.0，128 CCU，有效期 2026-11-24 至 2027-02-22；DLS 下发 24 小时租约，`nvidia-gridd` 自动续期，要求续期时 DLS 在线。Client Configuration Token 属于凭据，**不纳入仓库**。

## 3. 验收清单 T1–T10（全部通过）

| # | 测试 | 通过标准 | 结果 |
|---|---|---|---|
| T1 | ESXi 宿主机 `nvidia-smi` | 列出 Tesla P40，守护进程 running | 通过（11-24） |
| T2 | 客机系统与内核 | Ubuntu 24.04.4，GA 6.8，无 HWE | 两台通过（`6.8.0-151-generic`） |
| T3 | DOCA 驱动 | DKMS installed，模块位于 `updates/dkms` | 两台通过 |
| T3a | 网卡状态 | `mlx5_0` PORT_ACTIVE，Ethernet，active_mtu 4096 | 两台通过 |
| T4 | 挂 vGPU 前 RoCE 基线 | `ib_write_bw` ≈ 24.49 Gb/s | 通过（24.49） |
| T5 | vGPU 客机驱动 | `dkms status` 中 nvidia installed | 两台通过（`535.261.03`） |
| T6 | 挂 P40-12Q 后 `nvidia-smi` | ~12 GB，Licensed | 两台通过（`GRID P40-12Q`，12288 MiB，PCI `03:01.0`） |
| T7 | CUDA `deviceQuery` | Result = PASS，CC 6.1 | 两台通过（Driver 12.2 / Runtime 12.9） |
| T8 | 挂 vGPU 后 RoCE 复测 | 与 T4 同量级 | 通过：**24.46 Gb/s**（T4 为 24.49，差 0.1%），GID[3] 一致 |
| T9 | NCCL `all_reduce_perf`（2 rank） | 跑完且有 `NET/IB` | 通过：8 B–128 MB，8 字节到 128 MB 全过，`Out of bounds values: 0 OK`，128 MB 时 busbw ≈ 1.7 GB/s |
| T10 | 重启后许可恢复 | 重启后仍 Licensed | 通过（12-10：前晚全关，次日先 DLS 后两机，自动恢复） |

> 说明：这里的 T 编号沿用 vGPU 手册的验收清单；测试方案里另有一组以「T5 分时并发（nbody/gpu-burn 同时满载）」为核心的编号，其**双机同时满载的吞吐对照尚未实测**（见路线图）。所以「总吞吐接近一块 P40」是 vGPU 时间片的架构语义，不是本次实验量出来的结论，本文不把它当作实测数据。

## 4. NCCL over RoCE 与拓扑（实测）

两台虚机在同一张 P40 的两个 vGPU 上，经 ConnectX-4 25GbE RoCE 做 2-rank `all_reduce`：

```text
ubuntu1                                                   ubuntu2
GPU 显存 → 主机内存（pinned buffer）→ 网卡 RoCE ══ 网卡 → 主机内存 → GPU 显存
```

- `nvidia-smi topo -m`：`GPU0 ↔ NIC0 = PHB`；虚机内 4 个 vCPU 全部亲和一个 NUMA 节点。
- NCCL 导出的拓扑 XML：`mlx5_0 speed="25000" gdr="0"`；GPU `sm="61" gdr="0"`。
- 日志判定：`Using network IB`，设备 `mlx5_0:1/RoCE`，bootstrap 走管理网 `ens34`（`.89/.68`）。
- 性能量级：小消息（几 KB）延迟约 2.2 ms，是控制路径 + 主机中转开销；128 MB 时 busbw ≈ 1.7 GB/s，约为 25G 线速（3.1 GB/s）的一半多，说明 GPU→主机内存拷贝也是瓶颈之一。**该项只验证连通性，不代表性能。**
- 该拓扑是 ESXi 呈现给虚机的虚拟拓扑（GPU 与网卡同在虚拟总线 `03:`），不代表物理机 PCIe 布局，不能用来推断真机上的距离。

## 5. 限制（必须写进结论）

1. **无 MIG**：P40 不支持硬件隔离；vGPU 是时间片，两个 vGPU 不能同时独占 3D/Compute 引擎，故障隔离弱于 MIG。
2. **无 GPUDirect RDMA**：vGPU 下 GDR 要求 SR-IOV，P40 不支持；NCCL 必须 `NCCL_NET_GDR_LEVEL=0` 走主机内存。
3. **无 NVLink / 无 P2P**：单卡虚机不存在 GPU 间直连；NCCL 走 RoCE 也要经 CPU bounce。
4. **生命周期已结束**：vGPU 16.x 是最后版本，没有后续修复；CUDA 13.0 起不支持 Pascal，只能用 12.x。
5. **仅实验室路径**：不是可支持的生产设计。

## 6. 踩过的坑

| 问题 | 现象 | 原因与处理 |
|---|---|---|
| 客机驱动编译失败 | Ubuntu 26.04（内核 7.0）上 `--dkms` 编译不过 | 回退 24.04 GA 内核 6.8；这正是测试方案预设的回退判定 |
| `.vmx` 里 vGPU 参数消失 | 改内存 / 改 vCPU 后 `pciPassthru1` 只剩 `fbSizeMB`（共出现 3 次） | Host Client 保存配置时清掉了手动加的 3 行；开机前 `grep -i pciPassthru1`，缺则 `echo >>` 补回 `present / vgpu / virtualDev` 并 reload |
| 许可 Unlicensed | Linux 先于 DLS 开机时短暂 Unlicensed | 等 DLS 就绪后 `systemctl restart nvidia-gridd`；固定开机顺序：DLS → ubuntu1 → ubuntu2 |
| `nvidia-smi` 报驱动未通信 | 挂 vGPU 之前正常 | 客机此时没有 NVIDIA 设备，模块不加载；`dkms status` 为 installed 才是此步判据 |
| `deviceQuery` 之外的样例 | `bandwidthTest` 在 v12.9 cuda-samples 中已移除 | 以 `deviceQuery` PASS 为主判据；带宽由 RoCE 测试提供 |
| P40 直通冲突 | — | P40 从 ESXi PCI Passthrough 列表移出，交给 NVIDIA VIB；网卡继续直通，两者不要配成同一块设备的 Passthrough |

## 7. 结论

- 一张 24 GB 的 P40 被成功虚拟化为两块 12 GB、可各自跑 CUDA 的 vGPU，**许可、重启恢复、CUDA、RoCE、NCCL 五项全部验收通过**。
- vGPU 叠加没有破坏 RoCE 数据面（24.46 vs 24.49 Gb/s），验证了「先建网络基线、再叠加 GPU 虚拟化」的拆解顺序是可靠的。
- 这套环境的天花板也很清楚：没有 GDR、没有 MIG、没有 NVLink、维护 EOL。后续训练/推理实验的所有性能判断，都要放在这个边界内解释。
