# Engine-OS Blending, Boot-to-Token Latency, Weight Layout & Minimal Userspace (`gfx1151`)

Research report for **`strix-os`** focused strictly on maximum inference speed for **one model, one engine** on **AMD Strix Halo (`gfx1151`, 128 GiB LPDDR5X-8000)**.

---

## 1. Executive Summary & The ~228 GB/s Reality Check

On a 128 GiB AMD Strix Halo APU (`gfx1151`), steady-state token generation (decode) is **strictly memory-bandwidth-bound** at an effective ceiling of **~228 GB/s** (LPDDR5X-8000).

- **Arithmetic ceiling example:** A ~5.64 GB/step active-weight MoE forward pass (e.g., a 4-bit EXL3 ~100 GiB MoE model) has a hard plain-decode physics ceiling of **~40.5 tok/s** on a single stream (`228 / 5.635`).
- **What actually beats the ceiling:** Algorithmic and engine-level levers—speculative drafting (MTP / DSpark, pushing effective decode to **~60–74 tok/s** single-stream), continuous batching (**~115 tok/s** combined at 4 streams), and exact prefix/KV reuse.
- **What Engine-OS blending actually wins:** A minimal OS *cannot* raise the 228 GB/s hardware ceiling. Instead, blending the engine and OS delivers four concrete, measurable wins:
  1. **Boot-to-First-Token (Cold Start):** Cutting total cold-boot-to-ready time from **2–6+ minutes** down to **~18–25 seconds** for a 100 GiB model (dominated by NVMe line rate).
  2. **Zero-Thrash Headroom & p99 Stability:** Keeping userspace to **~150–250 MiB PSS**, bypassing the Linux page cache for weights (`O_DIRECT`), and enforcing cgroup v2 guardrails so AMD KFD never enters a restore-worker thrash loop.
  3. **Zero-JIT Cold Starts:** Baking pre-compiled `gfx1151` `.hsaco` code objects directly into the appliance image.
  4. **Warm Prefix/KV Persistence:** Combining fast NVMe I/O with engine-level disk KV restore to cut repeat-session TTFT by **>95%** (e.g., 35K context from ~23 s to ~2 s, or ~17 s to <1 s).

---

## 2. Real Speed Gains vs. Placebo / Myths

| Lever | Target Metric | Real Gain or Placebo? | Evidence & Grounding (228 GB/s Ceiling) |
|---|---|---|---|
| **Engine choice** (Crucible / Gufo / Talus vs. stock ExLlamaV3 / llama.cpp) | tok/s, TTFT | **Massive real win** | Same 4.05-bit EXL3 model: 32K TTFT **64.7 s → 15.9 s**; decode **25.6 → 59.6–74.0 tok/s** (with MTP). Engine kernels and scheduling dominate everything else. |
| **Pre-laid-out weights + `O_DIRECT` + `io_uring`** | Boot-to-token, RAM headroom | **Massive real win** | Eliminates CPU weight repacking and page-cache double-buffering. Cuts 100 GiB load from **178–355 s** (naive load/repack) toward **~14–20 s** (PCIe 4.0 NVMe line rate at 5–7 GB/s) while preventing KFD memory pressure. |
| **Pre-compiled `gfx1151` `.hsaco` code objects** | Boot-to-token, first-call p99 | **Real win** | Eliminates `hipRTC` / `comgr` / Triton JIT compilation stalls (seconds to minutes on cold boot) by shipping `--offload-arch=gfx1151` binaries offline. |
| **Engine-level KV / prefix disk restore** | Repeat-session TTFT | **Massive real win** | Restoring cached prefix/KV state from NVMe cuts median first-token latency by **~95–97%** (e.g., 35K–38K context in ~0.7–2.1 s vs. 17–23 s cold prefill). |
| **Page-cache bypass (`O_DIRECT`) on 128 GiB UMA** | Stability, p99, max context | **Real win** | On 128 GiB UMA, a 100 GiB model leaves ~22 GiB for KV + OS. Buffered `mmap` pollutes page cache and triggers KFD restore-worker thrash; `O_DIRECT` avoids double-buffering completely. |
| **Direct PID-1 engine boot (no systemd)** | Boot-to-token | **Marginal / poor trade-off** | Saves **~1.0–1.5 s** of userspace init—noise next to a 14–20 s NVMe weight load and 3–8 s UEFI POST—while forfeiting cgroup v2 KFD guardrails, SSH triage, and atomic updates. |
| **Yocto / Buildroot "RAM savings"** | Usable VRAM / tok/s | **Placebo / myth** | On 128 GiB Strix Halo, ~2.0 GiB is irreducible Linux `struct page` metadata and ~0.8 GiB is zone reserve. A lean standard Linux userspace is already ~150–250 MiB PSS; Yocto does not recover gigabytes of RAM or add tok/s. |
| **Stripping idle background daemons** | Steady-state tok/s | **Mostly placebo (small p99 win)** | Removing desktop/GUI/audio/indexers prevents occasional scheduling jitter (helps p99), but adds **~0% steady-state tok/s** once the GPU is saturated at ~228 GB/s. |

---

## 3. Pushing the Single-Model, Single-Engine Appliance

### A. Cold Boot-to-First-Token Latency Budget (100 GiB Model)

| Phase | Naive Linux + Stock Engine | Blended `strix-os` Appliance | Primary Bottleneck |
|---|---|---|---|
| 1. UEFI / Firmware POST | 5–10 s | 3–8 s | Hardware / BIOS (outside OS control) |
| 2. Kernel + Initramfs / UKI | 3–8 s | **0.8–1.5 s** | Stripped kernel + EROFS UKI |
| 3. Userspace + GPU/KFD Init | 3–10 s | **0.5–1.0 s** | Minimal systemd targets + `amdgpu`/`kfd` |
| 4. HIP Runtime + Kernel Compile | 10–60+ s (JIT/comgr) | **0.2–0.5 s** | Pre-compiled `gfx1151` `.hsaco` in image |
| 5. 100 GiB Weight Load | 120–355 s (`mmap`/repack) | **14–20 s** | PCIe 4.0 NVMe line rate (5–7 GB/s) via `io_uring` + `O_DIRECT` |
| 6. First Token (TTFT) | 20–65 s (cold 32K) | **<1 s (warm KV) / ~15.9 s (cold 32K)** | Compute / memory bandwidth |
| **Total Cold Boot-to-Ready** | **~2.5–7+ minutes** | **~19–31 seconds** | **NVMe sequential read bandwidth** |

**Takeaway:** Once JIT compilation and CPU weight repacking are eliminated, **NVMe sequential read speed is >65% of total boot-to-ready time**. Optimizing userspace init below ~1 second yields negligible end-to-end return.

### B. Weight Layout & NVMe Direct I/O Architecture

To approach NVMe line rate (5–7 GB/s on PCIe 4.0) without triggering unified-memory thrash:

1. **Pre-Laid-Out Binary Weight Images (Zero-Repack Format):**
   - Standard distribution formats (Safetensors, generic GGUF/EXL3 shards) often require CPU-side header parsing, tensor transposition, or quant-block repacking at load time.
   - An appliance-blended workflow runs a one-time offline "pack" step on install/download that writes a **contiguous, 4 KiB / 2 MiB-aligned binary image** matching the exact memory layout expected by the engine's `gfx1151` HIP kernels.
2. **`io_uring` + `O_DIRECT` into Pre-Allocated GTT Buffers:**
   - Allocate the target GPU-accessible unified memory (GTT) upfront at engine startup (aligned to 4 KiB / 2 MiB boundaries).
   - Stream the pre-laid-out weight image directly from NVMe into those buffers using **`io_uring` with `O_DIRECT`** (and registered fixed buffers / high queue depth).
   - **Why not `mmap`?** On a 128 GiB UMA host loading a 100 GiB model, `mmap` populates the Linux page cache, causing double-buffering pressure, evicting active pages, and risking the AMD KFD restore-worker thrash loop. `O_DIRECT` bypasses the page cache completely.
   - **Future-proofing (`io_uring` + `DMA-BUF`):** Experimental Linux storage-to-GPU `DMA-BUF` paths remove even host-side staging on discrete GPUs; on Strix Halo's unified memory, direct `O_DIRECT` DMA into GTT-mapped host RAM already achieves zero-copy semantics without extra PCIe hops.
3. **SSD-Backed Sparse Tables (Engram/PLE & Cold Experts):**
   - For architectures that keep 36–200 GB lookup tables on NVMe, `io_uring` + `O_DIRECT` random-read IOPS directly gate decode throughput. Keeping the NVMe queue dedicated to the engine (no background scrubbers, indexers, or swap traffic) is critical.

### C. Pre-Compiled HIP / HSA Code Objects

- Build the engine and any custom kernels strictly with `--offload-arch=gfx1151` so native `.hsaco` binaries are embedded in the appliance image.
- Pin the exact ROCm/HIP runtime (e.g., ROCm 7.2.4 or validated 10.x) alongside the engine inside the same immutable layer so runtime/compiler mismatches never trigger `hipRTC` or `comgr` fallback compilation.
- If any framework component uses Triton or dynamic kernels, pre-warm and bake the read-only kernel cache into the image.

### D. Minimal OS Base Comparison for a Speed Appliance

| OS Base Architecture | Boot-to-Engine | Userspace RAM (PSS) | ROCm/HIP & Engine Maintenance | KFD Guardrails & Updates | Verdict |
|---|---|---|---|---|---|
| **1. Stripped Kernel + Custom PID-1 Initramfs** | **~0.3–0.5 s** | ~50–100 MiB | Painful: manual libc/ROCm bundling, no supervisor, no SSH/triage unless hand-rolled | None built-in; full image reflash on every change | **Not recommended** (saves ~1 s out of a ~20 s boot; high operational cost) |
| **2. `systemd-sysext` + EROFS + UKI** (or **`bootc` immutable OCI**) | **~1.0–1.5 s** | ~150–250 MiB | **Excellent:** Base OS, ROCm runtime, and Engine cleanly separated into immutable EROFS / OCI layers | Native cgroup v2 KFD memory budgets, `dm-verity`, atomic A/B rollback | **Recommended** |
| **3. Buildroot / Yocto (Poky)** | ~1.0–2.0 s | ~100–200 MiB | **Poor:** High recipe maintenance for ROCm/HIP/Rust/Python (reason OKO stayed Vulkan-only) | Custom A/B plumbing required | **Not recommended** |

**Why `systemd-sysext` + EROFS (or `bootc` OCI) wins:**
- **Zero speed penalty:** Once the engine is running, steady-state tok/s is identical to a PID-1 initramfs.
- **Clean Engine-OS Blending:** The base OS stays ultra-lean and pinned, while the **Engine + ROCm runtime + pre-compiled `gfx1151` `.hsaco` + pre-warmed caches** ship as a single versioned, read-only EROFS `sysext` (or OCI layer). Swapping or upgrading the engine is an atomic, instant operation.

---

## 4. Highest-Leverage Engine-OS Blending Wins for `strix-os`

1. **Ship an immutable `systemd-sysext` + EROFS (or `bootc`) base** with a stripped, pinned kernel and ~150–250 MiB userspace—skipping both Yocto maintenance overhead and fragile PID-1 hacks.
2. **Pre-bake `gfx1151` `.hsaco` code objects** and pin the exact ROCm/HIP runtime per engine layer to guarantee **zero-JIT cold starts**.
3. **Adopt `io_uring` + `O_DIRECT` loading of pre-laid-out, GPU-aligned weight images** (plus engine-level KV/prefix disk restore) to hit **~14–20 s** cold loads for 100 GiB models and **<1–2 s** warm-session TTFT without polluting the page cache.
4. **Enforce cgroup v2 memory ceilings and zero-swap-for-GPU policies** so unified memory stays predictable at the 100+ GiB boundary with zero KFD restore-worker thrash.
5. **Respect the ~228 GB/s physics ceiling:** Focus engineering effort on the fastest HIP-native engines (Crucible / Gufo / Talus), speculative drafting (MTP/DSpark), and KV reuse—not chasing phantom tok/s from userspace minimalism.
