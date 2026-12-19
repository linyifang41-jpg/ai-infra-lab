import time
import torch

dev = "cuda"
print(torch.cuda.get_device_name(0), "mem GB:", round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1))

def bench(dtype, n=4096, iters=20):
    a = torch.randn(n, n, device=dev, dtype=dtype)
    b = torch.randn(n, n, device=dev, dtype=dtype)
    for _ in range(3):
        a @ b
    torch.cuda.synchronize()
    t = time.time()
    for _ in range(iters):
        a @ b
    torch.cuda.synchronize()
    dt = (time.time() - t) / iters
    tflops = 2 * n ** 3 / dt / 1e12
    print(f"{str(dtype):16s} n={n}  {dt * 1000:.1f} ms/iter  {tflops:.2f} TFLOPS")

bench(torch.float32)
bench(torch.float16)
