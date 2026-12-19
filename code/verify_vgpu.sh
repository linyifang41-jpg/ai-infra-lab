#!/usr/bin/env bash
# Quick health check for the P40 vGPU guest: device, license, topology, CUDA.
#
# Usage: bash code/verify_vgpu.sh
set -uo pipefail

echo "== GPU =="
nvidia-smi -L || true
nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv || true

echo
echo "== License =="
license="$(nvidia-smi -q 2>/dev/null | grep -i -A3 'License' || true)"
echo "${license:-<nvidia-smi -q returned nothing>}"
if [[ -z "$license" ]] || ! grep -qi 'Licensed' <<<"$license"; then
  echo "WARNING: license not Licensed — check nvidia-gridd and DLS reachability" >&2
fi

echo
echo "== Topology =="
nvidia-smi topo -m || true

echo
echo "== System =="
uname -r
nproc
if command -v nvcc >/dev/null 2>&1; then
  nvcc --version | tail -2
else
  echo "nvcc not found in PATH"
fi
