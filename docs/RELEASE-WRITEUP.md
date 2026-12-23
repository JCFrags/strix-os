# `strix-os`: Building an Ultra-Lean Linux Base for Dual-Node AMD Strix Halo Inference

This write-up documents what actually moved the needle (and what didn't) while building `strix-os`—a **204 MiB immutable A/B EROFS Linux base** for single- and dual-node AMD Strix Halo (`gfx1151`, 128 GiB LPDDR5X-8000) inference.

Rather than shipping a rigid all-in-one distro or an engine manager that breaks every time upstream flags change, `strix-os` gives you the **verified OS/kernel/RDMA/memory foundation** plus clean `systemd-sysext` recipes so you (or your coding agent) can drop in any engine in minutes.

---

## 1. Bare-Metal Results (Dual 128 GiB Strix Halo, 2-Rail USB4 RDMA)

All numbers below were measured on bare metal running **DeepSeek-V4.1-Flash-1214 (2.9 bpw EXL3, 198.4 GiB)** across two 128 GiB Strix Halo nodes linked by two 40 Gbps USB4 cables:

| Metric | `strix-os` | Notes |
|---|---|---|
| **1-Chat Code (drafts on)** | **`85.53 tok/s`** median (`85.81` peak) | `+10.9%` vs. StrixFold Dec 2026 headline (`77.1 tok/s`) |
| **64K Cold Prompt Reading** | **`1,627.5–1,861.6 tok/s`** | `64K` cold (`cached=0`); `+6.8%` to `+22.1%` vs. `1,524 tok/s` |
| **8 Chats Concurrent (drafts on)** | **`139.25 tok/s`** (`150.94` peak) | `+33.9%` vs. `104 tok/s` |
| **219K Long Context** | **48–57 tok/s flat** | `18.5+ GiB` free/node, `0 B` swap, `0` KFD evictions |
| **Real Multi-Turn Agentic Coding** | **`73.25 tok/s`** effective | 3D browser app task (`Mia-AiLab` DERISKED 2.9bpw) |
| **Native USB4 RDMA (`thunderbolt_ibverbs`)** | **`7.8 µs` one-way / `34.35 Gb/s`** | Single rail (`12.08 µs` min 64 B RTT); `37.46 Gb/s` 2-rail `uc_oneway` |
| **Cold Boot & Idle** | **`11–15 s` boot, `14.6 W` idle** | `512 MiB` UMA, `124 GiB` GTT per node (`248 GiB` combined) |

---

## 2. The 6 Things That Actually Made It Fast

1. **Native 2-Rail USB4 RDMA (`neuhaus/donnerkeule` `thunderbolt_ibverbs`) + `TF_COLL_BULK=rdma_dma`:**
   - Moving TP2 collectives from TCP to native USB4 RDMA jumped 1-stream decode by **+49.3%** and 4-stream decode by **+148.6%**.
   - **Critical prefill catch:** Default `TF_COLL_BULK=legacy` silently fell back to 2.5 GbE LAN during 2048-row prefill, leaving both GPUs **86% idle (`38 W`)** at ~240 tok/s. Setting `TF_COLL_BULK=rdma_dma` (`CHUNK_MIB=2`, `WINDOW=2` hardened default) plus `TF_DS_PREFILL_SPLIT=256`, `TF_DS_PREFILL_SPLIT_LARGE=1`, `TF_DS_HIPBLASLT=1251`, `TF_DS_PREFILL_MOE_ATOMIC=1`, and `TF_DS_ENGRAM_AIO=1` lifted 64K cold prefill **6.4×** to **`1,627.5–1,861.6 tok/s`**.
   - **Kernel build note:** Ensure `CONFIG_INFINIBAND_USER_MEM=y` is enabled *before* compiling `thunderbolt_ibverbs.ko`, otherwise `ib_umem_get_va()` inlines `-EOPNOTSUPP` on `ibv_reg_mr`.
2. **Fixing Hidden PPT Asymmetry (`ryzenadj` 120 / 160 / 140 W):**
   - Telemetry caught one node PPT-capped at `85 W` STAPM while its peer ran at `120–137 W`, throttling the entire lockstep TP2 cluster. Matching both nodes via `ryzenadj` added **+3.2% decode** at just `53–56 °C`.
3. **512 MiB UMA Carveout Without Flashing BIOS:**
   - Even when the OEM BIOS menu hides 512 MiB, Linux's `amdgpu` sysfs carveout API (`uma/carveout_options`) exposes `0 = 512 MB` and persists cleanly across reboots—unlocking **124 GiB GTT** (`ttm.pages_limit=32505856`) per node (`248 GiB` combined) with zero BIOS flash risk.
4. **Zero-Daemon `systemd-sysext` Engine Isolation:**
   - Packaging engines + private ROCm runtimes into read-only EROFS `sysext` images eliminates Podman/Docker daemon overhead and lets you swap engines (`Crucible`, `StrixFold`, dev/quantization stacks) in seconds without polluting the host OS.
5. **KFD-Safe Memory Guardrails:**
   - `vm.swappiness=0`, `/tmp` `tmpfs` capped at `4 GiB` (so a stray `/tmp` write can never OOM a 128 GiB box), and `strix-system.slice` (`MemoryMax=4G`) prevent KFD restore-worker thrash loops.
6. **Contiguous 2 MiB-Aligned `.strixpack` + `O_DIRECT` Loading:**
   - Bypasses Linux's page cache when loading 67–100 GiB weights (`3.86–5.87 GiB/s` sustained, `16.35 s` cold load for `67.73 GB`), preventing page-cache double-buffering and KFD reclaim stalls.

---

## 3. Myths We Busted on Bare Metal (Skip These)

- **Static `hugetlbfs` (1G/2M) + `hugetlb_free_vmemmap=on`:** AMD KFD/TTM cannot allocate GPU weights from static `hugetlbfs` pools—reserving them actively *starves* GTT and saves **0 MiB**. Use `transparent_hugepage=madvise` so `ttm_pool` allocates 2 MiB buddy pages automatically.
- **Replicating DSpark on 2-Rail USB4 RDMA (`TF_DS_DSPARK_REP=1`):** We built and bit-exact A/B tested replicating the 3 `mtp.*` draft stages to eliminate 6 draft RDMA all-gathers. Result: **`-4.9%` slower** on 1-stream (`54.54 → 51.88 tok/s`) because 2-rail USB4 RDMA (`7.8 µs`) is cheaper than giving up **2× aggregate LPDDR5X bandwidth** (`512 GB/s` TP2 vs `256 GB/s` single-node). Keep `REP=0` on RDMA; use `REP=1` only on slower TCP links.
- **Forcing `power_dpm_force_performance_level=high` on Single-Node Shared PPT:** On single-node Crucible, `dpm=auto` beat `high` by **+2.9%** on 16K decode by not wasting shared APU PPT. (On dual-box StrixFold with `ryzenadj 120/140/160 W`, `high` edged out `auto` by +0.6–1.1%.)
- **Linux `7.4` final vs. `7.3.10`:** On `amd_iommu=off`, 7.3 and 7.4 are speed-tied. **Linux 7.4 final** (now the `strix-os` default, verified on bare metal with `amdgpu 3.65.0`, KFD, `124 GiB` GTT, and `thunderbolt_ibverbs.ko`) enables AMD IOMMU `PerfOpt` by default for `strix-safe` (eliminating the large-transfer GTT/pinned-memory penalty when IOMMU is on) and adds `io_uring` DMA-BUF support for future direct NVMe→GPU weight loading.
- **`HSA_USE_SVM=0` / `HSA_ENABLE_SDMA=0` / `ROCBLAS_USE_HIPBLASLT=1` on AOT HIP engines:** Measured `0.0% / -0.7%` on StrixFold AOT HIP (helpful for PyTorch/vLLM/BLAS engines, neutral on hand-written AOT HIP).

---

## 4. Adapting `strix-os` for Your Own Box (or Agent)

1. **Build the minimal kernel + RDMA module:**
   ```bash
   ./kernel/build-kernel.sh
   ./kernel/rdma/build-strix-rdma.sh
   ```
2. **Build the immutable EROFS rootfs:**
   ```bash
   ./rootfs/build-rootfs.sh
   ```
3. **Package your engine as a `sysext`:** Use `sysext/strixfold-gfx1151/build-sysext.sh` or `sysext/crucible-gfx1151/build-sysext.sh` as a template (always build with `umask 0022`).
4. **Verify everything before flashing:**
   ```bash
   make check
   ```
