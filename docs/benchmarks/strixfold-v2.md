# Dual-Box `strix-os` v2 + USB4 RDMA + StrixFold Benchmark & Bring-Up Report

## Overview

This report documents the dual-node bare-metal bring-up of **`strix-os` v2** (Linux `7.3.10`, read-only EROFS rootfs, `systemd-sysext` engine overlays, `512 MiB` BIOS UMA carveout, `124 GiB` GTT per node) across two AMD Strix Halo (`gfx1151`, 128 GiB LPDDR5X-8000) nodes connected via dual Gen3x2 USB4 cables, running native USB4 RDMA (`thunderbolt_ibverbs`) and **StrixFold** (`DeepSeek-V4.1-Flash` EXL3 2.9bpw).

---

## 1. Dual-Node `strix-os` v2 Appliance State

| Metric | Node 0 (Rank 0) | Node 1 (Rank 1) | Combined |
|---|---|---|---|
| **Kernel** | Linux `7.3.10` (`strix-max`) | Linux `7.3.10` (`strix-max`) | Linux `7.3.10` |
| **Cold Boot Time** | **11 s** | **15 s** | — |
| **BIOS UMA Carveout** | `512 MiB` | `512 MiB` | `1.0 GiB` |
| **TTM GTT Limit** | `124 GiB` (`32505856` pages) | `124 GiB` (`32505856` pages) | **248 GiB live** |
| **Idle `MemAvailable`** | `123 GiB` (`1.3 GiB` OS footprint) | `123 GiB` (`1.2 GiB` OS footprint) | `246 GiB` |
| **Swap** | `0 B` (`vm.swappiness=0`) | `0 B` (`vm.swappiness=0`) | `0 B` |
| **`VAR_DATA` Storage** | `838 GiB` ext4 (`noatime`) | `906 GiB` ext4 (`noatime`) | `1.74 TiB` |

### Key Bring-Up Fixes Baked into `strix-os` v2
- **124 GiB GTT Default (`32505856` pages / 4 GiB OS headroom):** Verified stable on bare metal with `512 MiB` VRAM carveout; updated in `rootfs/boot/loader/entries/strix-max.conf`, `strix-safe.conf`, and `rootfs/build-rootfs.sh`.
- **`umask 0022` Rootfs/Sysext Packaging:** Enforced `umask 0022` (`0644`/`0755` permissions) during EROFS extraction/repacking so non-root system services (`systemd-networkd`, `dbus`) read `/etc/systemd/network/*` and execute `/usr/bin/*` cleanly.
- **USB4 Cable + AMI BIOS POST Note:** Unplugging dual USB4 cables during BIOS/EFI boot-order transitions avoids AMI BIOS POST hangs on Strix Halo; replacing legacy GRUB EFI binaries with `systemd-boot` eliminates `grub rescue>` fallbacks.

---

## 2. Native USB4 RDMA (`thunderbolt_ibverbs`) on Linux `7.3.10`

- **Kernel Config:** Enabled `CONFIG_CONFIGFS_FS=m`, `CONFIG_INFINIBAND=m`, `CONFIG_INFINIBAND_USER_VERBS=m`, `CONFIG_INFINIBAND_USER_ACCESS=m` in `kernel/configs/strix-halo.fragment`.
- **Out-of-Tree Module:** Updated `kernel/rdma/build-strix-rdma.sh` to build `thunderbolt_ibverbs.ko` (`neuhaus/donnerkeule`, GPL-2.0, opt-in blacklisted by default in `/etc/modprobe.d/strix-rdma-optin.conf`).
- **Dual-Cable Bring-Up:** Loading `thunderbolt_ibverbs` on both nodes automatically bound **4 native InfiniBand RDMA devices** (`usb4_rdma0`, `usb4_rdma1`, `usb4_rdma5`, `usb4_rdma6`, `backend=native`, port state `4: ACTIVE`) across both USB4 cables.
- **Userspace Verbs:** Bundled `rdma-core` v56.0 + `libusb4_rdma-rdmav34.so` inside `strixfold-gfx1151.raw` (`ibv_get_device_list` enumerates all 4 native devices).
- **Fixed `ibv_reg_mr` `EOPNOTSUPP`:** `thunderbolt_ibverbs.ko` was originally compiled before `CONFIG_INFINIBAND_USER_MEM` was enabled, causing `ib_umem_get_va()` to inline `-EOPNOTSUPP` in `tbv_reg_user_mr()`. Rebuilding against the `7.3.10` tree with `CONFIG_INFINIBAND_USER_MEM=1` and `CONFIG_INFINIBAND_VIRT_DMA=1` (loaded with `dmabuf_verbs=0 roce_netdev=eno1`, GID index `1`) resolved `ibv_reg_mr` cleanly.

### Native USB4 RDMA Microbenchmarks (`usb4_rdma0`, Single Rail, Node 0 ↔ Node 1)

| Transfer | Min | p50 | Avg | Throughput (Min / p50 / Avg) |
|---|---|---|---|---|
| **64 B SEND RTT (1,000 iters)** | **12.08 µs** | **15.57 µs** (~7.8 µs one-way) | 17.63 µs | — |
| **4,096 B SEND RTT (1,000 iters)** | **19.72 µs** | **22.48 µs** | 75.68 µs | — |
| **1 MiB One-Way SEND (500 iters)** | **244.20 µs** | **249.31 µs** | 276.30 µs | **34.35 / 33.65 / 30.36 Gb/s** |

---

## 3. StrixFold (`gfx1151`) Sysext & DeepSeek-V4.1-Flash 2.9bpw Results

### Sysext Build (`sysext/strixfold-gfx1151/build-sysext.sh`)
- Built all **280/280 Triton AOT launches** (202 distinct variants, 0 failed) + `zig build native-hip -Doptimize=ReleaseFast -Dhip-arch=gfx1151` -> **172 HSACO objects, 349 HIP kernels**.
- Packaged as a self-contained **256 MiB** EROFS `systemd-sysext` (`strixfold-gfx1151.raw`) containing `tensorfold-native`, `tf-dsv41-lanes`, `tf-dsv41-rank-cache`, `tf-hip-kit`, private ROCm 10.1 runtime, and `rdma-core` v56.0.

### Model Compatibility Finding (`Mia-AiLab` vs `nixlab` 2.9bpw)
- **`Mia-AiLab/DeepSeek-V4.1-Flash-1214-DERISKED-EXL3-v3-2.9bpw` (199 GiB):** Keeps `layers.*.attn.compressor.wkv.weight` as unquantized BF16, whereas StrixFold (`plan.zig` / `weights.zig`) hardcodes `attn.compressor.wkv` as EXL3 trellis (`MissingTensor`).
- **`nixlab/DeepSeek-V4.1-Flash-1214-EXL3-2.9bpw` (`rev=31507125`, 197 GiB):** Officially locked in StrixFold; reuses the exact **190 GiB** 1214 Engram shards (`model-00047/00048-of-00048.safetensors`). Built `rank0-cache` (`100 GiB`, `4m01s`) and `rank1-cache` (`100 GiB`, `3m51s`) cleanly via `tf-dsv41-rank-cache`.

### Dual-Box Cold Load & Memory Footprint (`nixlab-1214-2.9bpw`, TP=2)

| Metric | Node 0 (Rank 0) | Node 1 (Rank 1) |
|---|---|---|
| **Kit & 349 HIP Code Objects Load** | `0.07 s` | `0.04 s` |
| **Rank Cache Open & Validate** | `0.13 s` | `0.15 s` |
| **Weights Load (`99.2 GiB`/rank)** | **`22.09 s` (`4.5 GiB/s`)** | **`26.09 s` (`3.8 GiB/s`)** |
| **GPU Upload (`99.2 GiB`/rank)** | `0.54 s` (`183.9 GiB/s`) | `0.50 s` (`198.0 GiB/s`) |
| **Total Model Open (Ready)** | **`24.48 s` (`4.1 GiB/s`)** | **`26.89 s` (`3.7 GiB/s`)** |
| **Post-Load `MemAvailable`** | **`16 GiB` free** (`108/124 GiB` used) | **`16 GiB` free** (`108/124 GiB` used) |
| **Swap / KFD Evictions** | **`0 B` / `0` evictions** | **`0 B` / `0` evictions** |
| **OpenAI HTTP Endpoint (`/v1/models`)** | Live (`dsv41`, `drafts: on`, `context: 8174`, `parallel: 4`) | Worker attached (`29500`) |

### Live Dual-Box StrixFold Throughput (`nixlab-1214-2.9bpw`, TP=2, Drafted)

Bundling ROCm 10.1's `blas_lib_gfx1151.kpack` (`4.7 MiB`) and `hipblaslt/library/gfx1151/` (`13 MiB`) into `strixfold-gfx1151.raw` (`271 MiB` EROFS, `umask 0022`) resolved `hipErrorInvalidDeviceFunction (98)` on `hipblasSgemm`. Both transports produced bit-for-bit identical output SHAs (`--parallel 4 --context 8192`, drafts=on, greedy, `TF_DS_AUX=hip`, `105 GiB` used / `19 GiB` `MemAvailable` per node, `0 B` swap, `0` KFD evictions).

| Workload | Metric | TCP (`TF_COLL_KIND=proxy`) | Native USB4 RDMA (`TF_COLL_KIND=rdma`, `usb4_rdma0`) | RDMA vs TCP |
|---|---|---|---|---|
| **1-Stream** (727 prompt, 256 gen) | **TTFT / Prefill** | `3.617 s` (**200.97 tok/s**) | `3.315 s` (**219.34 tok/s**) | **+9.1%** |
| **1-Stream** (727 prompt, 256 gen) | **Drafted Decode** | **33.47 tok/s** (`56.4%` accept, `2.78` tok/rnd) | **49.97 tok/s** (`62.8%` accept, `2.75` tok/rnd) | **+49.3%** |
| **4-Stream Concurrent** (4×732 prompt, 4×256 gen) | **Wall Time / Avg TTFT** | `39.72 s` / `16.610 s` | `33.11 s` / `15.598 s` | **-16.6% wall** |
| **4-Stream Concurrent** (4×732 prompt, 4×256 gen) | **Per-Stream Decode (Avg)** | **18.61 tok/s** (`13.65–25.13`) | **46.27 tok/s** (`30.42–53.47`) | **+148.6%** |
| **4-Stream Concurrent** (4×732 prompt, 4×256 gen) | **Aggregate Completion** | **25.78 tok/s** (`1,024 tok / 39.72 s`) | **30.93 tok/s** (`1,024 tok / 33.11 s`) | **+20.0%** |

### Permanent EROFS RDMA Bake, 2-Rail Dual-Cable Striping & Hill-Climb Scoreboard

1. **Permanent EROFS Rootfs Bake (Slot A + Slot B, Reboot-Verified):**
   - Baked the rebuilt `thunderbolt_ibverbs.ko` (`CONFIG_INFINIBAND_USER_MEM=1`), `/etc/modprobe.d/strix-rdma-optin.conf` (`options thunderbolt_ibverbs dmabuf_verbs=0 roce_netdev=eno1`), and `/etc/modules-load.d/strix-rdma.conf` permanently into both A/B EROFS rootfs partitions on Node 0 and Node 1.
   - Verified across cold reboot: all 4 native USB4 RDMA devices (`usb4_rdma0`/`usb4_rdma1` on PCIe USB4 controller `c6:00.5`, `usb4_rdma5`/`usb4_rdma6` on `c6:00.6`) come up `4: ACTIVE` automatically with `dmabuf_verbs=0` and `roce_netdev=eno1`.
2. **2-Rail Dual-Cable RDMA Striping (`usb4_rdma0` + `usb4_rdma5`):**
   - Simultaneous 2-rail `uc_oneway` (1 MiB, MTU 4096, depth 4): `18.60 Gb/s` (`usb4_rdma0`) + `18.86 Gb/s` (`usb4_rdma5`) = **`37.46 Gb/s` aggregate** (2× single-rail `uc_oneway` throughput across separate physical USB4 controllers).
   - Enabled in StrixFold via `TF_COLL_KIND=rdma`, `TF_RDMA_DEVICES=usb4_rdma0,usb4_rdma0`, `TF_RDMA_DEVICES2=usb4_rdma5,usb4_rdma5`, `TF_RDMA_GID_INDEX=1`, `TF_TP_STRIPE=<rank0-ip>`, `TF_COLL_PROXY_STRIPE_KIB=16` (and `64`), plus HIP Graphs (`TF_DS_GRAPHS=1` on Rank 0, `--graphs 1` on Rank 1). Startup handshake confirmed `rdma_proxy second rail on usb4_rdma5 (mtu 5)`.
3. **Final Hill-Climb Scoreboard (`nixlab-1214-2.9bpw`, TP=2, 2-Rail RDMA + HIP Graphs, `dpm=auto`, 44–54 °C under load):**

| Workload (512 gen tok/stream) | Metric | StrixFold Headline | `strix-os` v2 (2-Rail RDMA + HIP Graphs) | vs Headline |
|---|---|---|---|---|
| **1-Stream Coding** (`enable_thinking=false`) | **Drafted Decode** | `52.84 tok/s` | **66.61 tok/s** (`TTFT=0.410 s`) | **+26.1%** |
| **4-Stream Concurrent Coding** (4×512 = 2,048 gen) | **Combined Decode** | `88.51 tok/s` | **93.98 tok/s** (`92.54 tok/s` agg wall, `22.13 s`) | **+6.2%** |
| **4-Stream Concurrent Essay** (`thinking=true`, 4×512) | **Combined Decode** | — | **72.15 tok/s** (`71.05 tok/s` agg wall, `28.82 s`) | — |
| **1-Stream Essay** (`thinking=true`, 512 gen) | **Drafted Decode** | — | **43.40 tok/s** (`55.6%` accept, `2.26` tok/rnd) | — |

---

## 4. Linux `7.4.0-rc7` AMD IOMMU `PerfOpt` A/B Test

Built minimal Linux `7.4.0-rc7` with `kernel/configs/strix-halo.fragment` (`3m00s` on 32 cores) and A/B tested on Node 0 via one-shot `systemd-boot` entries (`ttm.pages_limit=32505856`, ROCm 10.1 `libamdhip64.so`).

- **`dmesg` confirmation (IOMMU-ON):** `AMD-Vi: Extended features (0x246577efa2254afa, 0x10): PPR NX GT [5] IA GA PC GA_vAPIC PerfOpt` — AMD IOMMU `PerfOpt` active with `Translated` default domain and `lazy` TLB invalidation.

| HIP Memory / DMA Metric | `7.4.0-rc7` IOMMU-ON (`PerfOpt`) | `7.4.0-rc7` `amd_iommu=off` | Delta |
|---|---|---|---|
| **512 MiB Pinned H2D / D2H / D2D** | `88.12 / 86.77 / 106.04 GB/s` | `87.31 / 86.44 / 106.19 GB/s` | **~0% (parity)** |
| **64 MiB Pinned H2D / D2H / D2D** | `81.85 / 79.80 / 105.10 GB/s` | `86.64 / 87.17 / 104.90 GB/s` | `-5.5% / -8.5% / +0.2%` |
| **512 MiB Pageable H2D / D2H** | `61.09–64.68 / 61.74–62.15 GB/s` | `65.67 / 66.11 GB/s` | `-1.5% to -7.0%` |
| **64 MiB Pageable H2D / D2H** | `57.06 / 54.08 GB/s` | `55.94 / 55.14 GB/s` | **~0% (parity)** |
| **`hipMalloc` + `hipFree` (4 / 64 MiB med)** | `0.164 ms / 0.818 ms` | `0.164 ms / 0.823 ms` | **identical** |
| **`hipHostRegister` + `Unregister` (64 MiB med)** | `0.352–0.434 ms` | `0.265 ms` | `+0.09–0.17 ms` |

**Takeaway:** Linux `7.4` AMD IOMMU `PerfOpt` eliminates the large-transfer pinned/GTT penalty (512 MiB H2D/D2H/D2D and `hipMalloc`/`hipFree` match `amd_iommu=off`), leaving only a ~5–8% hit on smaller 64 MiB pinned copies / pageable DMA and ~0.1 ms extra on `hipHostRegister`.
