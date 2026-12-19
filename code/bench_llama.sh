#!/usr/bin/env bash
# Standard llama.cpp benchmark: GPU (all layers offloaded) vs CPU (8 vCPU).
#
# Usage: bash code/bench_llama.sh /path/to/model-Q4_K_M.gguf
# Env:   LLAMA_BIN (default: ./build/bin), REPS (default: 3)
set -euo pipefail

MODEL="${1:?usage: $0 /path/to/model.gguf}"
BIN="${LLAMA_BIN:-./build/bin}"
REPS="${REPS:-3}"

echo "== GPU: -ngl 99 =="
"$BIN/llama-bench" -m "$MODEL" -ngl 99 -p 512 -n 128 -r "$REPS" | tee -a llama_bench_gpu.txt

echo
echo "== CPU: -ngl 0 =="
"$BIN/llama-bench" -m "$MODEL" -ngl 0 -p 512 -n 128 -r "$REPS" | tee -a llama_bench_cpu.txt

echo
echo "logs: llama_bench_gpu.txt, llama_bench_cpu.txt"
