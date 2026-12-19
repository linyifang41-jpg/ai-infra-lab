# 05 · 单卡推理：llama.cpp on Pascal

> 原始手册：[P40-AI-Training-Inference-Lab-Guide.html](manuals/P40-AI-Training-Inference-Lab-Guide.html) 阶段 2 · 脚本：[`code/bench_llama.sh`](../code/bench_llama.sh) · 实测于 2026-12-11（ubuntu2）

## 1. 为什么是 llama.cpp

| 引擎 | 最低架构要求 | P40（`sm_61`）能否使用 |
|---|---|---|
| vLLM | compute capability ≥ 7.5 | ✗ |
| SGLang | ≥ sm_80 | ✗ |
| **llama.cpp** | 支持 Pascal，含整数/量化内核 | ✓ |

同时 CUDA 13.0 起不再支持 Pascal，因此整条链路固定在 **CUDA 12.9 + `sm_61`**；客机驱动 535 的 CUDA 上限是 12.2，靠 CUDA 12 系列的小版本兼容运行。

## 2. 编译：为 Pascal 定制的 CMake 选项

```bash
sudo apt install -y libcublas-dev-12-9     # 精简 CUDA 12.9 里没有 cuBLAS 开发包
cmake -B build \
  -DGGML_CUDA=ON \
  -DCMAKE_CUDA_ARCHITECTURES=61 \
  -DGGML_CUDA_FORCE_MMQ=ON \
  -DGGML_CUDA_F16=OFF \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda-12.9/bin/nvcc \
  -DGGML_CUDA_COMPRESSION_MODE=none \
  -DLLAMA_CURL=OFF
cmake --build build --config Release -j4
```

| 选项 | 作用 |
|---|---|
| `CMAKE_CUDA_ARCHITECTURES=61` | 只生成 P40 能执行的 `sm_61` 代码 |
| `GGML_CUDA_FORCE_MMQ=ON` | 强制走整数矩阵乘内核（量化模型的关键路径） |
| `GGML_CUDA_F16=OFF` | 避开 Pascal 上很慢的 FP16 路径 |
| `GGML_CUDA_COMPRESSION_MODE=none` | **踩坑后加的**：关闭 GPU 代码压缩（见 §5） |
| `LLAMA_CURL=OFF` | 不需要内置模型下载，减少依赖 |
| `-j4` | 8 vCPU / 16 GB 内存下不让 nvcc 并行吃满内存 |

编译产物：`llama-cli`、`llama-bench`、`llama-server`；`--list-devices` 可见 `CUDA0: GRID P40-12Q (12288 MiB, 11293 MiB free)`。

## 3. 模型与测速

模型：**Llama 3.1 8B Instruct Q4_K_M**（GGUF 4.58 GiB / 4.92 GB，8.03 B 参数），经 `hf-mirror.com` 下载（`huggingface.co` 直连不通）。`llama-bench` 标准测速，`-p 512 -n 128`：

| 设备 | pp512（预填充） | tg128（生成） |
|---|---|---|
| **GPU**（`-ngl 99`，全层 offload） | **970.33 ± 1.58 t/s** | **46.30 ± 0.02 t/s** |
| CPU（`-ngl 0`，8 vCPU） | 375.81 ± 2.29 t/s | 6.52 ± 0.03 t/s |
| GPU / CPU | **2.6×** | **7.1×** |

- 生成阶段受**显存带宽**约束：每 token 读约 4.92 GB 权重，46.3 t/s ≈ 228 GB/s，约为 P40 理论带宽（约 346 GB/s，理论值）的 66%。
- 预填充约是生成速度的 21 倍 → 「首字延迟」与「生成速度」必须分开评测，这也是推理服务把 TTFT 与 TPOT 分开定义的原因。
- 误差极小（±1.58 / ±0.02）说明测试期间 GPU 稳定；测试时另一台虚机没有并发占用 GPU。
- 实际问答（`llama-cli`）：提示处理约 354–414 t/s，生成约 45 t/s；生成时 `nvidia-smi` 显存 **5204 / 12288 MiB**，GPU 利用率约 **94%**，证明模型确实在 GPU 上（`-ngl 0` 行 backend 列仍显示 CUDA 只代表编译带了 CUDA）。

## 4. 结果怎么读（以及一个被纠正的推理）

一开始我想把 970 t/s 的预填充按 `2 × 参数 × token` 折算成 TFLOPS，得到 15.6 TFLOPS 超过 FP32 峰值，从而推断「走了 INT8 路径」。
**这个推理不成立**：Q4_K 是量化格式，整数内核的吞吐不能拿 FP32 浮点峰值来换算；CPU 预填充也有 376 t/s，而 8 vCPU 的 FP32 峰值远低于 6 TFLOPS，同样说明换算失效。**正确用法是只与同设备其他配置比（GPU vs CPU 2.6×），不折算 TFLOPS。** 该更正写入了原始手册。

## 5. 踩坑记录

| 问题 | 现象 | 原因与处理 |
|---|---|---|
| **内核镜像无效** | `llama-cli` 加载模型后第一次 GPU 计算（rms_norm）崩溃：`CUDA error: device kernel image is invalid` | llama.cpp 默认 `GGML_CUDA_COMPRESSION_MODE=size`（需 CUDA 12.8+）压缩 GPU 代码；CUDA 12.9 编译的内核在 535 驱动（CUDA 12.2 上限）上读不了。改 `none` 重编译后正常。**教训：工具链新于驱动时，`--list-devices` 成功 ≠ 内核能执行。** |
| 系统缺 cuBLAS | 无 `libcublas` | `apt install libcublas-dev-12-9`（不要装 13.x） |
| 模型下载不通 | `huggingface.co` 返回 000 | `export HF_ENDPOINT=https://hf-mirror.com` |
| CLI 参数变化 | `-no-cnv` 不识别 | 新版本改用 `-st --no-display-prompt` |
| 日志找不到 offload 行 | tee 到文件后 grep 不到 CUDA/offload | 原因未查清（不影响结论）；改用 `nvidia-smi` 显存/利用率确认 GPU 占用 |
| 长编译受 SSH 影响 | 中途断线 | 编译/训练放 tmux；重连后用 `pgrep`、`ls build/bin` 判断进度 |

## 6. 尚未完成（阶段 2 剩余项）

- **2.4 上下文长度与显存**：`-c 4096` 与 `-c 16384` 下 KV cache 的显存增长、8B 模型在 12 GB 上能开的最大上下文 —— 命令已写在手册，未实测。
- **2.5 OpenAI 兼容 HTTP 服务**：`llama-server --host 0.0.0.0 --port 8080` 并从 Mac 调 `/v1/chat/completions` —— 命令已写，未实测。

这两项列入 [路线图](07-roadmap.md)。
