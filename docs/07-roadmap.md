# 07 · 状态与路线图

截止 **2026-12-12**（手册 v0.4）的真实状态。已完成 = 有实测数字；未完成 = 命令写在手册里但没跑，或明确标注「待验证」。

## 1. 总体进度

| 阶段 | 内容 | 状态 | 产出 |
|---|---|---|---|
| — | ConnectX-4 Lx RoCE 点对点 | **完成** | 24.49 Gb/s、1.15 µs、抓包对账 |
| — | P40 分时 vGPU 双虚机 | **完成**（T1–T10） | 2×P40-12Q、24.46 Gb/s、NCCL 连通 |
| 0 | 打底：扩盘、内存、PyTorch、算力基线 | **完成** | FP32 8.83 / FP16 10.06 TFLOPS |
| 1 | 单卡训练：ResNet、AMP、batch 扫描、nanoGPT | **基本完成** | 8676 img/s、稳态显存 0.38 GiB、val 1.456 |
| 2 | 单卡推理：llama.cpp | **进行中**（2.1–2.3 完成） | GPU 970/46.3 t/s vs CPU 376/6.52 t/s |
| 3 | 双节点 DDP（NCCL over RoCE vs TCP vs Gloo） | **待做** | — |
| 4 | 分布式推理：llama.cpp RPC 跨两台 | **选做，待做** | — |
| 5 | 平台化：K8s / GPU 调度 / 监控 | **选做，待规划** | — |

## 2. 未完成清单（按优先级）

| 优先级 | 事项 | 说明 |
|---|---|---|
| P0 | **阶段 3 双节点 DDP** | 两台基线已对齐（各 8 vCPU / 16 GB / 47 GB，ResNet-18 差约 5%）；用 `torchrun` 2 节点 × 1 进程跑 `train_cifar.py`，对比 NCCL-RoCE / TCP / Gloo 的扩展效率与通信占比。需要先在 ubuntu1 上装 cuBLAS 并编译 llama.cpp（为阶段 4） |
| P1 | 2.4 上下文长度与显存 | `-c 4096` vs `-c 16384` 的 KV cache 增长；8B 模型在 12 GB 上的最大上下文 |
| P1 | 2.5 OpenAI 兼容 HTTP 服务 | `llama-server --host 0.0.0.0 --port 8080`，从 Mac 调 `/v1/chat/completions` |
| P1 | vGPU 分时并发实测 | 两台同时 `nbody / gpu-burn`，量 P_solo、P_concurrent 与二者之和，验证「总吞吐 ≈ 单卡」；并测故障隔离（一台 OOM / 硬重启，对端是否存活） |
| P2 | 1.4 稳态重测 | `cudnn.benchmark` 开/关各多 epoch、同条件重测，解决吞吐方向矛盾 |
| P2 | ubuntu1 的 batch 扫描 | 补齐与 ubuntu2 的对照；ubuntu1 装 cuBLAS + 编译 llama.cpp |
| P2 | T9 在 8 vCPU 下重跑 | 对齐两台基线后再作为 DDP 的通信参考 |
| P3 | 阶段 4 RPC 分布式推理 | llama.cpp `-DGGML_RPC=ON`，把单卡放不下的模型拆到两台，对比拆分前后 tokens/s；实测 RoCE 数据面是否被使用 |
| P3 | 阶段 5 平台化 | K8s、GPU 调度、监控；另行规划 |
| P3 | NUMA 落位确认 | `esxtop` 看两台虚机实际落在哪个物理 NUMA 节点；P40/网卡在节点 0 |

## 3. 阶段 3 的初步设计（尚未执行）

- **变量**（同一脚本、数据、batch，每组至少 4 个 epoch 取后几个稳态）：
  - A. NCCL over RoCE（`NCCL_IB_HCA=mlx5_0`、`NCCL_IB_GID_INDEX=3`、`NCCL_SOCKET_IFNAME=ens34`、`NCCL_NET_GDR_LEVEL=0`）
  - B. NCCL over TCP（`NCCL_IB_DISABLE=1`、`NCCL_SOCKET_IFNAME=ens64np`，同一张 25G 卡走内核栈）
  - C. NCCL over TCP（`NCCL_SOCKET_IFNAME=ens34`，管理网）
  - D. Gloo（`--backend gloo`、`GLOO_SOCKET_IFNAME=ens34`）
- **指标**：每 epoch 的 global img/s、per-GPU img/s、扩展效率（2 卡 global ÷ 2 × 单卡基线）、通信时间占比（把 batch 调小让通信占比上升）。
- **预期要小心的点**：两张 vGPU 共用同一块 P40 的引擎时间片，所以「双节点 DDP」的性能上限仍受一块 P40 限制；这组实验的价值在于比较**通信后端**与**通信占比**，而不是证明线性加速。这一点必须在结论里写清楚，不能把时间片共享误读为双卡扩展。
- **已写但未执行的命令**（原始手册 3.4–3.6）：`torchrun --nnodes=2 --nproc_per_node=1 --node_rank=0/1 --master_addr=192.168.50.89 --master_port=29500 train_cifar.py --epochs 4`。

## 4. 如果继续做：我希望得到的三个答案

1. **RoCE 对 DDP 值多少**：在同一块 P40 的时间片约束下，NCCL-RoCE vs Gloo 的通信占比差异是否显著、在什么 batch 大小下开始主导。
2. **12 GB vGPU 的推理边界**：8B Q4 模型在不同上下文长度下的显存曲线，给出「12 GB 能开多长上下文」的具体数字，以及 `llama-server` 并发请求下的表现。
3. **分时 vGPU 的真实代价**：双机同时满载时单机吞吐掉多少、调度公平性（Equal Share vs Best Effort）如何体现 —— 把架构文档里的「分时语义」变成实测曲线。
