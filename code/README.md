# 实验脚本

四个训练/验证脚本直接从原始手册的实测代码中摘出，保持原样；三个 shell 脚本把手册里的关键检查与测速命令做成了可重复调用的小工具。所有参数默认值对应本实验环境（Ubuntu 24.04 客机、`mlx5_0`/`rocep3s0`、`192.168.20.11/12`），换机器请按实际修改。

| 文件 | 用途 | 依赖 |
|---|---|---|
| `check_torch.py` | 验证 PyTorch 能否使用 vGPU：设备名、compute capability、arch list、NCCL 版本、一次 4096² matmul | PyTorch（CUDA wheel） |
| `check_kernels.py` | 验证卷积 + 反向传播 + FP16 matmul + cuDNN | 同上 |
| `bench_matmul.py` | FP32 / FP16 4096² 矩阵乘算力基准（预热 3 次、计时 20 次） | 同上 |
| `train_cifar.py` | CIFAR-10 ResNet-18/50 训练基准，支持 AMP、单卡与 `torchrun` DDP、逐 epoch 吞吐/显存 | torchvision |
| `verify_vgpu.sh` | vGPU 状态巡检：设备、显存、许可、拓扑、内核与 nvcc | `nvidia-smi` |
| `bench_roce.sh` | perftest 带宽/时延，server/client 两个角色 | `perftest` |
| `bench_llama.sh` | llama.cpp GPU vs CPU 标准测速（pp512 / tg128） | 已编译的 llama.cpp |

## 常用命令

```bash
# 1) 验证 PyTorch + P40
python code/check_torch.py
python code/check_kernels.py
python code/bench_matmul.py

# 2) 单卡训练基线（8 vCPU 建议 --workers 6）
python code/train_cifar.py --epochs 4
python code/train_cifar.py --epochs 3 --arch resnet50 --bs 64
python code/train_cifar.py --epochs 3 --arch resnet50 --bs 64 --amp
python code/train_cifar.py --epochs 3 --bs 256 --workers 6

# 3) 双节点 DDP（尚未在本项目实测，命令来自原始手册 3.4）
#    ubuntu1 (rank 0)
torchrun --nnodes=2 --nproc_per_node=1 --node_rank=0 \
  --master_addr=192.168.50.89 --master_port=29500 code/train_cifar.py --epochs 4
#    ubuntu2 (rank 1)
torchrun --nnodes=2 --nproc_per_node=1 --node_rank=1 \
  --master_addr=192.168.50.89 --master_port=29500 code/train_cifar.py --epochs 4

# 4) RoCE 点对点（先 server 后 client）
DEV=rocep3s0 GID=3 bash code/bench_roce.sh server
DEV=rocep3s0 GID=3 HOST=192.168.20.11 bash code/bench_roce.sh client
DURATION=300 DEV=rocep3s0 GID=3 HOST=192.168.20.11 bash code/bench_roce.sh client   # 5 分钟稳定性

# 5) vGPU 巡检与 llama.cpp 测速
bash code/verify_vgpu.sh
LLAMA_BIN=~/lab/llama.cpp/build/bin bash code/bench_llama.sh ~/models/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf
```

## 关于 `train_cifar.py` 的一处读法

脚本打印的 `peak mem` 来自 `torch.cuda.max_memory_allocated()`，包含 `cudnn.benchmark=True` 试算法阶段的临时工作区（一次性能看到 ~5 GiB）；它不是稳态需求。要看真实稳态峰值，在每个 epoch 开头加 `torch.cuda.reset_peak_memory_stats()`（见原始手册 1.4 与 `docs/04-training.md` §5）。
