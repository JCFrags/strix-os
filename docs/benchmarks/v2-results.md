# `strix-os` v2 Release & Model Pack v2 Results (`gfx1151`, 128 GiB)

## 1. `strix-os` v2 Live Verification (Slot B, Immutable EROFS)

- **OS Image:** `strix-os v2` (`204 MiB` read-only EROFS on `ROOT_B`, `ROOT_A` intact for 1-command atomic A/B rollback).
- **Kernel:** Pinned minimal **Linux 7.3.10** (`15 MiB` `vmlinuz`, built-in `r8169`/NVMe/EROFS, in-tree `amdgpu`/KFD with upstream KFD fix `e6895021a328`).
- **Baked-in Bare-Metal Wins (`strix-max`):**
  - `amd_iommu=off`, `amd_pstate=active`, `processor.max_cstate=2`, `pcie_aspm=off`, `transparent_hugepage=madvise`, `ttm.pages_limit=31457280`, `vm.swappiness=0`.
  - `power_dpm_force_performance_level=auto` (shared-PPT APU win: **+2.9% 16K decode** over forced `high`).
  - Automatic `uma/carveout=0` (512 MiB UMA carveout via sysfs, zero BIOS flash) → **122,880 MiB (120 GiB) GTT**.
- **Idle Efficiency:** Idle power dropped from **`21.9 W` (41.0°C)** in v0.1 (`dpm=high`, `max_cstate=1`) to **`14.6 W` (36.0°C)** in v2 (**-7.3 W**).

## 2. Full 9-Shard Model Pack v2 (`.strixpack`) Cold `O_DIRECT` Benchmark

- **Model Variant:** Stock `turboderp__Qwen3.8-Flash-Next-exl3` (9 safetensors shards, `67.73 GB` payload; note: the local Swift/Uncensored EXL3 pack is Qwen4-35B `45.39 GB`, not Qwen3.8 Flash-Next).
- **Pack Format:** Contiguous 2 MiB-aligned `.strixpack` v1 archive with SHA-256 per-shard JSON manifest (`67,725,426,688` bytes).
- **Cold `O_DIRECT` Read (`drop_caches=3`, `strix-load-bench`):**
  - **Elapsed:** **`16.35 s`** (well under the `≤ 25 s` cold-load target)
  - **Sustained Throughput:** **`3.86 GiB/s`** (`pread+O_DIRECT`, zero Linux page-cache pollution)
  - **Single 8.06 GB Shard Peak:** **`5.67 GiB/s`** (`1.324 s`)
