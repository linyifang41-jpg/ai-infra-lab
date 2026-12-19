import torch
import torch.nn as nn

x = torch.randn(64, 3, 32, 32, device="cuda")
conv = nn.Conv2d(3, 16, 3, padding=1).cuda()
y = conv(x)
y.sum().backward()
torch.cuda.synchronize()
print("conv + backward ok", tuple(y.shape))

a = torch.randn(2048, 2048, device="cuda", dtype=torch.float16)
print("fp16 matmul ok", (a @ a).dtype)

print("cudnn available:", torch.backends.cudnn.is_available(), "version:", torch.backends.cudnn.version())
