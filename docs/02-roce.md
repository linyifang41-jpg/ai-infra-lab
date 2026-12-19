# 02 · ConnectX-4 Lx + ESXi：25GbE RoCE v2 点对点

> 原始手册（完整逐步命令、截图位、故障附录）：[RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html](manuals/RoCE-ConnectX4-ESXi-Lab-Manual-Ubuntu2604.html) · 41 节 · 实测于 2026-11-23 至 11-26

## 1. 要证明什么

在一台没有交换机的 ESXi 主机上，把 ConnectX-4 Lx 的两个物理口分别 PCI 直通给两台 Ubuntu 虚机，用一根 25GbE DAC 点对点直连，证明：

1. 双 PF 直通后两台虚机可同时开机，互不干扰（T-PF 系列 + Guest 重启隔离）；
2. 虚机内 `mlx5_0` 是 Ethernet 链路层，GID 索引 3 是 RoCE v2 地址，流量走数据口；
3. RDMA Write 达到线速量级、时延在微秒级，5 分钟持续写入不掉速；
4. 控制面（SSH）与数据面（RoCE）物理隔离：`down` 掉数据口，SSH 仍然可用；
5. 用抓包把 perftest 的控制面握手与数据面 RoCEv2 报文逐项对上。

**不要当成**：这不是交换机 RoCE 网络，没有 DCBX / PFC / ECN 拥塞实验（无拥塞点，做了也测不出效果）；也不是 GPUDirect RDMA 性能测试（此时还没挂 vGPU，但后续 vGPU 环境同样无 GDR）。

## 2. 设计与踩坑前的关键决定

| 决定 | 取值 | 原因 |
|---|---|---|
| 直通方式 | **双 PF 直通**（首选），SR-IOV 作为备选 | 与课程一致、配置最简单；ESXi 未拒绝拆分 |
| 管理面 | VMXNET3 `ens34` · `192.168.50.89/.68`，默认路由只走它 | 防止 RoCE 口配错把自己锁在虚机外 |
| 数据面 | `ens64np0/np1` · `192.168.20.11/.12/24`，**无默认路由** | 只承载 RoCEv2 与 ARP |
| 客机系统 | Ubuntu 26.04.1 LTS，内核 `7.0.0-44-generic`，内核自带 `mlx5_core` | 26.04 无 DOCA 仓库，直接用官方 `rdma-core 61.0 / perftest 25.01.0` |
| MTU | Ethernet MTU 9000；RDMA `active_mtu 4096` | CX-4 Lx 的 `max_mtu` 上限就是 4096，64 KB 消息由硬件切成 16 个 4096 字节包 |
| 内存 | 全部预留（All locked）、Above 4G Decoding、EFI | 直通必需项 |

固件方面查到一个坑：这张卡是 **Lenovo OEM 版**（PSID `LNV2420110034`，Part `01GR252_Ax`，FW `14.30.1004`），`mlxfwmanager` 报 `No matching image found` —— NVIDIA 通用 14.32.1912 镜像与 PSID 不匹配，因此**保持原固件不刷**。另外 ConnectX-4 **Lx** 是纯以太网芯片，不能切 InfiniBand（只有非 Lx 的 VPI 卡可以）。

## 3. 验证路径（六步）

```
T-PF1  宿主机 esxcli 看两个 Function 的 Passthrough Capable / 无 Dependent Device
T-PF3  ESXi 勾选直通 → 两台虚机各挂一个口 → 同时开机
T-PF4  运行期隔离：分别重启 Guest，检查对端不断、带宽恢复
RDMA 层  lspci → ethtool 25G → ibv_devinfo (link_layer Ethernet / PORT_ACTIVE)
        → rdma link → GID 表（索引 3 = ::ffff:192.168.20.x, RoCE v2）
perftest  ib_write_bw / ib_write_lat（-x 3 指定 RoCE v2 GID）
负例     ip link set ens64np0 down → SSH 仍通 → 再 up
```

## 4. 实测结果

| 项目 | 结果 | 判断 |
|---|---|---|
| 链路 | 25G 自动协商，`Link detected: yes`，Speed 25000Mb/s | 正常 |
| `ibv_devinfo` | `link_layer: Ethernet`，`state: PORT_ACTIVE`，`active_mtu: 4096` | 正常（`transport: InfiniBand (0)` 是 RoCE 设备的固定显示，判断口类型只看 link_layer） |
| RC RDMA Write 带宽（64 KB，1 QP） | **24.49 Gb/s** | 25G 线速的约 98%，已跑满 |
| 5 分钟持续写入（`-D 300`） | 平均 **24.49 Gb/s**，无掉速 | 稳定 |
| RDMA Write 时延（2 B，1000 次） | typical **1.15 µs**，avg 1.17，p99 1.34，max 8.17 | 点对点 RoCE 正常 |
| GID[3] | `::ffff:192.168.20.11 ↔ ::ffff:192.168.20.12`，类型 RoCE v2 | 流量走数据口 |
| Guest 重启隔离（两轮） | 设备名 `mlx5_0` → `rocep3s0`，重建后带宽 **24.50 Gb/s** | 通过（设备名变化） |
| 负例：数据口 down | SSH 仍通 | 控制面/数据面隔离 |
| 不做的项 | PFC/ECN 拥塞测试、固件刷写、IB 模式 | 无交换机，无拥塞点；OEM 固件不匹配 |

> 设备改名不是故障：`mlx5_0` 是内核枚举名，`rocep3s0` 是 rdma-core 按 PCI 地址生成的持久化命名（`rocep<bus>s<slot>`）；重启后用 `ls /sys/class/infiniband` 取实际名字即可。

## 5. 抓包剖析：perftest 到底发了什么

用 tcpdump + Wireshark 同时抓管理网与数据面，把一次 `ib_write_bw`（10 × 64 KB）拆成五个阶段：

| 阶段 | 协议/端口 | 时间线（相对首帧） | 内容 |
|---|---|---|---|
| ① 版本交换 | TCP 18515 | 0 ms | 交换 perftest 版本串（`6.24`） |
| ② 参数协商 | TCP 18515 | ~0.4 ms | 消息大小、迭代次数等 |
| ③ QP 地址交换 | TCP 18515 | — | 两轮各 108 字节，含 GID `::ffff:192.168.20.11/.12`、QPN、PSN、rkey |
| ④ RDMA Write | **UDP 4791（RoCEv2）** | ~1.0 s 窗口 | 10 × 64 KB 数据报文（每消息 16 包） |
| ⑤ 结果回传 | TCP 18515 | +1484.2 ～ 1485.8 ms | 交换 8 字节统计值：消息大小、迭代数、带宽、消息率 |

**对账结果**：抓到的带宽字段 `23.4250–23.4252 Gb/s`、消息率 `0.044680 Mpps` 与 `10 × 65536 bit ÷ 23.42496 Gb/s ≈ 223.8 µs` 完全自洽；最后一个数据包的 PSN 恰好等于起始 PSN + 160 − 1，说明 160 个包都已发出。

**一个反直觉的发现**：pcap 里只有 160 个数据包中的一部分，按抓包时间算只有 ~4.8 Gb/s，但 perftest 报告 23.42 Gb/s 且正常完成 —— **丢的是抓包，不是网络**（RDMA sniffer 在高线速下丢包）。这也解释了为什么 `tcpdump -i ens64np1` 抓不到 RoCE 数据面：UDP 4791 由网卡硬件直收直发，绕过内核栈；要抓数据面需从 RDMA 设备（`rocep3s0`）用支持 RDMA sniffer 的 libpcap，且系统自带的 tcpdump 会被 AppArmor 限制。

## 6. 遇到的坑与处理

| 问题 | 原因 | 处理 |
|---|---|---|
| 安装 DOCA 后 `libhns` 等报错、版本混杂 | 26.04 没有 DOCA 仓库，混装旧源包 | 清理 DOCA 源，全部换成 26.04 官方 `rdma-core` / `perftest`（附录 A） |
| `mlxlink` 命令不存在 | 26.04 的 `mstflint` 包不提供（`dpkg -L` 已确认） | 用 `ethtool -S` / `ethtool --show-fec` 替代 |
| `ibdev2netdev`、`show_gids` 不存在 | 属 OFED / mlnx-tools，官方源没有 | 用 `rdma link show` 与 sysfs 遍历替代 |
| 两张虚机工具版本不一致 | 分次安装 | 用 `dpkg -l rdma-core libibverbs1 perftest \| grep ^ii` 对齐 |
| `mstconfig` 报 vfio 错误 | 网卡已直通给虚机，宿主机无法访问 | 不在虚机里改固件；需要时回到宿主维护窗口 |
| 抓包时带宽数字对不上 | sniffer 丢包，不是链路问题 | 用 PSN 连续性 + perftest 自洽性交叉验证 |
| 重启后设备名变化 | udev/rdma-core 持久化命名生效 | 脚本用 `ls /sys/class/infiniband \| head -1` 取设备名 |

## 7. 结论

1. **25GbE RoCE v2 点对点在这套环境里可以稳定跑满**（24.49 Gb/s，98% 线速；1.15 µs 时延），满足后续 NCCL / DDP 实验对数据面的要求。
2. 虚拟化层的关键不是「勾直通」本身，而是**把控制面和数据面的地址规划、内存预留、IOMMU、MTU 这些约束一次定死**，之后所有排障才能收敛。
3. 先做功能基线（带宽/时延/负例），再叠加 vGPU —— 这样 P40 挂上来之后 RoCE 若出问题，可以立刻二分定位。这也是 [03 · vGPU 实验](03-vgpu.md) 能把「加 vGPU 后网络无退化」作为一项明确验收的原因。
