import argparse
import os
import time

import torch
import torch.distributed as dist
import torch.nn as nn
import torchvision
import torchvision.transforms as T
from torch.nn.parallel import DistributedDataParallel as DDP
from torch.utils.data import DataLoader
from torch.utils.data.distributed import DistributedSampler

p = argparse.ArgumentParser()
p.add_argument("--arch", default="resnet18")
p.add_argument("--bs", type=int, default=128, help="per-GPU batch size")
p.add_argument("--epochs", type=int, default=3)
p.add_argument("--amp", action="store_true", help="fp16 autocast")
p.add_argument("--workers", type=int, default=3)
p.add_argument("--backend", default="nccl")
p.add_argument("--data", default=os.path.expanduser("~/data"))
args = p.parse_args()

ddp = "RANK" in os.environ
if ddp:
    dist.init_process_group(backend=args.backend)
    rank, world = dist.get_rank(), dist.get_world_size()
    local_rank = int(os.environ["LOCAL_RANK"])
else:
    rank, world, local_rank = 0, 1, 0

torch.cuda.set_device(local_rank)
dev = torch.device("cuda", local_rank)
torch.backends.cudnn.benchmark = True

tf = T.Compose([
    T.RandomCrop(32, padding=4),
    T.RandomHorizontalFlip(),
    T.ToTensor(),
    T.Normalize((0.4914, 0.4822, 0.4465), (0.2470, 0.2435, 0.2616)),
])

if local_rank == 0:
    torchvision.datasets.CIFAR10(args.data, train=True, download=True)
if ddp:
    dist.barrier()

ds = torchvision.datasets.CIFAR10(args.data, train=True, download=False, transform=tf)
sampler = DistributedSampler(ds, shuffle=True) if ddp else None
dl = DataLoader(ds, batch_size=args.bs, shuffle=(sampler is None), sampler=sampler,
                num_workers=args.workers, pin_memory=True, drop_last=True,
                persistent_workers=args.workers > 0)

model = getattr(torchvision.models, args.arch)(num_classes=10).to(dev)
if ddp:
    model = DDP(model, device_ids=[local_rank])

opt = torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.9, weight_decay=5e-4)
scaler = torch.amp.GradScaler("cuda", enabled=args.amp)
crit = nn.CrossEntropyLoss()

if rank == 0:
    print(f"arch={args.arch} bs/GPU={args.bs} world={world} amp={args.amp} backend={args.backend if ddp else 'none'}", flush=True)

for epoch in range(args.epochs):
    if sampler is not None:
        sampler.set_epoch(epoch)
    model.train()
    torch.cuda.synchronize()
    t0 = time.time()
    n = 0
    loss_sum = torch.zeros((), device=dev)
    for x, y in dl:
        x = x.to(dev, non_blocking=True)
        y = y.to(dev, non_blocking=True)
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.float16, enabled=args.amp):
            loss = crit(model(x), y)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        n += x.size(0)
        loss_sum += loss.detach()
    torch.cuda.synchronize()
    dt = time.time() - t0
    if rank == 0:
        print(f"epoch {epoch}  loss {loss_sum.item() / len(dl):.3f}  time {dt:.1f}s  "
              f"global {n * world / dt:.0f} img/s  per-GPU {n / dt:.0f} img/s  "
              f"peak mem {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB", flush=True)

if ddp:
    dist.destroy_process_group()
