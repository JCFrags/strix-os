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
| **TTM GTT Limit** | `124 GiB` (`32505856` pages) | `120 GiB` (`31457280`; `32505856` staged) | **244 GiB live (248 GiB staged)** |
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
- **Open Item:** Raw `ibv_reg_mr` currently returns `EOPNOTSUPP` on Linux `7.3.10` (`tbv_reg_user_mr` / `ib_umem_get_va` path); StrixFold dual-box bring-up used `TF_COLL_KIND=proxy` (`tcp_proxy` + `tcp_host`) cleanly while `ibv_reg_mr` is investigated.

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

### Open Item Before Token-Generation Throughput Numbers
- During the first prompt forward pass (`hipblasSgemm`), ROCm 10.1 `librocblas.so` returned `hipErrorInvalidDeviceFunction (98)` because the ROCm 10.1 kpack device-code archive (`.kpack`) for `librocblas` was not yet bundled alongside the Tensile `.hsaco`/`.dat` files in `strixfold-gfx1151.raw`.
- **Next step:** Bundle the ROCm 10.1 `rocblas` `.kpack` archive (or test TheRock 10.2 runtime) into `strixfold-gfx1151.raw`, then record 1-stream & 4-stream drafted decode + prefill tok/s and run the Linux `7.4` (AMD IOMMU PerfOpt) A/B comparison.
