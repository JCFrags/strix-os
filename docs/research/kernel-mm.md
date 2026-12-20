# Kernel, Memory, Hugepages, IOMMU & Scheduler Research (`strix-os`)

**Target:** Maximum single-model, single-engine local LLM inference speed on **AMD Strix Halo (`gfx1151` / Ryzen AI Max+ 395, 128 GiB LPDDR5X-8000 unified memory)**.  
**Scope:** Kernel tree selection, hugepages vs. TTM/KFD reality, IOMMU trade-offs, memory/thrash prevention, and CPU/IRQ/power tuning.

---

## 1. Linux Kernel Versions & Trees (`gfx1151`)

| Kernel / Tree | Status (Dec 2026) | `gfx1151` Speed & Stability Notes | Recommendation for `strix-os` |
|---|---|---|---|
| **Pre-6.18.4** | Legacy | Missing `gfx1151` KFD memory-limit fixes and `cwsr_size` / `ctl_stack_size` sysfs exports (causes VGPR mismatches, silent failures, or GPU resets). | **Do not use.** |
| **Linux 7.0 – 7.2** | EOL (7.2 EOL Nov 2026) | Mature `gfx1151` + `amdxdna` support; early 7.0 had KFD `kfd_process_wq_release` deadlocks under heavy `hipMallocManaged` load (fixed in later point releases). | Superseded. |
| **Linux 7.3 / 7.4** | Current stable (7.3 Oct 2026; 7.4 Dec 2026) | Controlled A/B tests between 7.2 and 7.3 show **parity** on inference speed. Leading Strix Halo inference setups run across 7.0, 7.2.7, 7.3.1, and 7.4 with no kernel-version speed gap once past the 6.18.4+ baseline. | **Recommended baseline (7.3/7.4 in-tree `amdgpu`).** |
| **CachyOS kernel** | Rolling (7.3.x / 7.4.x) | Adds `znver4`/`znver5` compiler flags and desktop-oriented scheduler patches (BORE/EEVDF). Convenient, but carries rolling-update churn and desktop defaults. | Reference only; not needed for a single-engine appliance. |
| **Custom minimal 7.3/7.4** | Pinned appliance build | In-tree `amdgpu` + matching `linux-firmware-amdgpu` (no out-of-tree DKMS, which breaks `/dev/kfd` on Strix Halo). Strips desktop/audio/BT/gaming bloat, minimizing idle RSS (~100–150 MiB) and boot-time RAM fragmentation. | **Best fit for `strix-os`.** |

**Key takeaway:** Kernel version alone does not move `tok/s` between 7.2, 7.3, and 7.4. Stability, **in-tree `amdgpu`** (never DKMS), matching `linux-firmware`, and a **clean, unfragmented boot** matter far more. Note also that Mesa is completely off the HIP/ROCm hot path.

---

## 2. Hugepages (`hugetlb_free_vmemmap=on`, 2 MiB / 1 GiB) with KFD / AMDGPU / TTM

### Can KFD / HIP map 1 GiB or 2 MiB `hugetlbfs` hugepages directly today?
**No — not for standard `hipMalloc` GPU allocations.**

- **How TTM actually allocates GTT memory:** When a ROCm/HIP engine (`Crucible`, `ExLlamaV3`, `llama.cpp` HIP) allocates model weights via `hipMalloc` → `kfd_ioctl_alloc_memory_of_gpu` → `amdgpu` TTM GTT buffer objects, `ttm_pool` allocates physical pages from the **Linux buddy allocator** (`alloc_pages`), attempting **order-9 (2 MiB)** contiguous chunks first and falling back to order-4 / order-0 if RAM is fragmented.
- **Why static `hugetlbfs` (1 GiB / 2 MiB) hurts:** `ttm_pool` **cannot** draw from pre-reserved `hugetlbfs` pools (`hugepagesz=1G` or `hugepagesz=2M`). Reserving static hugepages at boot removes that RAM from the buddy allocator and **shrinks the unified memory pool available to the GPU**.
- **What about `hugetlb_free_vmemmap=on`?** HugeTLB vmemmap optimization reclaims `struct page` metadata (~1.5% of reserved hugepage RAM) *only* for static `hugetlbfs` pages. Because TTM/KFD cannot use `hugetlbfs`, `hugetlb_free_vmemmap=on` yields **0 MiB savings** for GPU inference on Strix Halo.
- **Userptr / HMM / SVM caveat:** `amdgpu` GPUVM page tables and `hmm_range_fault` can map 2 MiB THP/hugetlb ranges for CPU-owned `userptr` or managed memory (`hipMallocManaged`), but mainstream inference engines do not back primary weight tensors with `hugetlbfs` userptr due to eviction/MMU-notifier overhead (see Section 4).

### How to actually get 2 MiB GPU TLB coverage on Strix Halo
1. **Unfragmented appliance boot:** Loading the model right after boot on a minimal OS lets `ttm_pool` satisfy nearly all allocations with **order-9 (2 MiB)** buddy pages automatically.
2. **Match `ttm.page_pool_size` to `ttm.pages_limit`:** Keeps freed 2 MiB TTM pages cached in the TTM pool so model reloads don't suffer buddy-allocator fragmentation.
3. **Enable Transparent Huge Pages (`transparent_hugepage=always`):** Backs host-side allocations, `mmap` staging, and any SVM/HMM buffers with 2 MiB pages without starving the buddy allocator.

---

## 3. IOMMU: `amd_iommu=off` vs. `iommu=pt`

Controlled A/B benchmarks on Strix Halo (`gfx1151`) show a sharp split between disabling the IOMMU and using passthrough mode:

| Mode | Prompt Processing (Prefill) | Token Generation (Decode) | Trade-offs / Caveats |
|---|---|---|---|
| **IOMMU On (default)** | Baseline | Baseline | Full DMA isolation; XDNA NPU (`/dev/accel/accel0`) works; USB4 DMA protection active. |
| **`iommu=pt`** | **~0% (flat)** | **~0% (flat)** | No measurable inference speedup over default IOMMU-on on Strix Halo. |
| **`amd_iommu=off`** | **+3% to +9%** (up to +8%+ on MoE / heavy prefill) | **+1% to +4%** (smaller on bandwidth-bound decode) | **Disables XDNA NPU**, removes USB4 DMA protection, disables VFIO/interrupt remapping. |

**Recommendation for `strix-os`:** Make **`amd_iommu=off`** the default for the dedicated single-model GPU appliance profile (where NPU and untrusted hotplug USB4 devices are unused), and provide a secondary GRUB/systemd-boot entry with IOMMU enabled for users who need NPU or USB4 DMA isolation.

---

## 4. TTM / GTT Sizing & KFD Restore-Worker Thrash Prevention

On Strix Halo, **system RAM pressure is GPU memory pressure**. When host RAM runs tight, the kernel reclaims pages and invalidates GPU userptr/SVM mappings via MMU notifiers. This can trap `amdgpu_amdkfd_restore_userptr_worker` / `svm_range_restore_work` in an **evict-and-restore livelock** (turning seconds into hours or deadlocking `kfd_process_wq_release`).

Clean-room mitigation principles for `strix-os`:
1. **BIOS Fixed VRAM Carve-Out → Minimum (`512 MiB`):** Larger fixed carve-outs (e.g., 16–64 GiB) add **0% speed** and only reduce flexible unified memory. Setting 512 MiB vs. 1 GiB reclaims up to 512 MiB for the shared pool.
2. **Unlock GTT with Explicit OS Headroom:** Set `ttm.pages_limit` and `ttm.page_pool_size` (in 4 KiB pages; `amdgpu.gttsize` is deprecated on modern kernels) to `MemTotal - 8 GiB` (e.g., `30408704` pages ≈ 116 GiB on a 128 GiB box, or up to `31457280` ≈ 120 GiB on an ultra-lean headless boot). Leaving 6–8 GiB of unallocated headroom ensures TTM rejects over-allocation cleanly instead of triggering kernel reclaim / KFD restore-worker thrash.
3. **Disable Swap / Prevent Competing Pressure:** Set `vm.swappiness=0` (and disable disk swap/zram for single-model pinned workloads). Confine non-inference system services in a cgroup v2 slice with a strict `memory.max` so background tasks can never trigger global reclaim.

---

## 5. Scheduler, IRQ Affinity, `amd_pstate` & Power/Thermal Tuning

- **`amd_pstate=active` + `performance` governor + shallow C-states:** Locking Zen 5 cores to peak boost and disabling deep fabric/CPU sleep states (e.g., `tuned` `accelerator-performance` profile or `processor.max_cstate=1`) eliminates frequency ramp lag during CPU–GPU kernel dispatch and KV-cache orchestration. Measured gains on Strix Halo: **+5% to +10.4% prompt processing** and lower TTFT jitter.
- **Power & Thermal Headroom:** Raising sustained package power (85 W → 120 W where board/cooling permits) yields **+5% to +10%**, and aggressive fan curves add **+3.7% to +4%** under sustained multi-stream load by preventing 100 °C throttling.
- **`isolcpus` / `nohz_full` / `rcu_nocbs` + IRQ Affinity:**
  - **Single-node GPU-bound decode:** Raw throughput gain is small (**0–2%**), primarily improving **p95/p99 token-latency consistency** by keeping OS timers and NVMe/NIC interrupts off the engine's dispatch thread.
  - **Multi-node split inference (USB4):** Combining CPU wake tuning (**+2.0%**), IRQ affinity (**+1.0%**), and MTU 9000 (**+1.9%**) measured **+4.9% decode throughput** (`tg128`).

---

## 6. Recommended Kernel Command Line (128 GiB Pure-GPU Appliance Profile)

```text
amd_iommu=off ttm.pages_limit=30408704 ttm.page_pool_size=30408704 transparent_hugepage=always amd_pstate=active processor.max_cstate=1
```
*(Optional for multi-node / ultra-low-jitter single-engine: add `isolcpus=managed_irq,domain,<engine_cores> nohz_full=<engine_cores> rcu_nocbs=<engine_cores>` and pin USB4/NVMe IRQs to housekeeping cores `0-1`.)*
