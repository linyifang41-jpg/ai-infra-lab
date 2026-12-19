import torch
print("torch", torch.__version__, "cuda", torch.version.cuda)
print("available:", torch.cuda.is_available())
print("device:", torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0))
print("arch list:", torch.cuda.get_arch_list())
print("nccl:", torch.cuda.nccl.version())
x = torch.randn(4096, 4096, device="cuda")
y = x @ x
torch.cuda.synchronize()
print("matmul ok:", tuple(y.shape))
