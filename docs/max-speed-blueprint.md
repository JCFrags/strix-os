# `strix-os` — Max-Speed Single-Model Blueprint (AMD Strix Halo `gfx1151`)

Synthesized from deep-dive research across kernel/memory ([kernel-mm.md](research/kernel-mm.md)), USB4 interconnects ([usb4-interconnect.md](research/usb4-interconnect.md)), ROCm/GPU/power ([rocm-gpu-stack.md](research/rocm-gpu-stack.md)), and engine-OS blending ([engine-os-blend.md](research/engine-os-blend.md)).

**Goal:** Maximum real-world speed (tok/s, TTFT, p99, and boot-to-first-token) for **one model, one engine** on single or dual AMD Strix Halo nodes.

---

## 1. The Ranked Speed Levers (What Actually Moves the Needle)

| Rank | Lever | Measured Gain | Layer | Caveats / Trade-offs |
|---|---|---|---|---|
| **1** | **Engine + drafting (Crucible/Gufo/Talus + MTP/DSpark)** | **2–4×** over stock `llama.cpp` (~60–74 tok/s 1-stream, ~115 tok/s 4-stream vs ~40.5 tok/s plain roof) | Engine | Biggest lever by far; OS cannot substitute for kernel/drafting efficiency. |
| **2** | **Native USB4 RDMA (`donnerkeule` / `strix-rdma`) for dual-node `TP=2`** | **+23% decode** (34.7 → 42.8 tok/s on Qwen Q8 MTP `TP=2`); 16 KiB latency **65 → 28 µs**; 61–75 Gb/s uni | Interconnect | Requires `amd_iommu=off`, out-of-tree GPL-2.0 module, Ethernet (`eno1`) for management. |
| **3** | **Power/thermal + CPU frequency (`amd_pstate=active`, `performance`, `max_cstate=1`, GPU DPM `high`, 85→120 W)** | **+5–10.4% prefill**, +5–10% sustained load (when cooled), +3.7–4% from fan boost | Power / Kernel | `ryzenadj` is capped by BIOS/PMFW & 95–100°C throttling; EC fan control must be DMI-allowlisted. |
| **4** | **`amd_iommu=off`** (not `iommu=pt`, which is ~0%) | **+3–9% prefill, +1–4% decode** across all engines | Kernel boot | Disables XDNA NPU, USB4 DMA isolation, and VFIO. Ship as default pure-GPU profile with IOMMU-on fallback. |
| **5** | **Dual Gen3×2 USB4 + MTU 9000 + IRQ/CPU wake** (when IOMMU stays on) | **+4.9% decode** from tuning; **+6–7% decode / +14–16% prefill** from 2nd cable | Interconnect | Preserves USB4 IP, DMA isolation, and NPU. Best default for StrixFold/PD. |
| **6** | **Pre-laid-out GPU-aligned weights + `io_uring` + `O_DIRECT` + AOT `gfx1151` `.hsaco`** | **100 GiB load: ~178–355 s → ~14–20 s**; eliminates 10–60 s JIT cold start | Engine + OS | Avoids page-cache double buffering and KFD restore-worker thrash. |
| **7** | **Engine-level KV/prefix disk restore** | **>95% lower repeat TTFT** (35K–38K context: ~17–23 s → ~0.7–2.1 s) | Engine + NVMe | Requires fast random-read NVMe and engine support. |

---

## 2. Myths & Dead Ends (Skip These)

- **Static `hugetlbfs` (1G/2M) + `hugetlb_free_vmemmap=on`:** AMD KFD/TTM **cannot** allocate GPU weights from static `hugetlbfs` pools—reserving them actively *starves* GTT and saves **0 MiB**. Instead, boot clean with `transparent_hugepage=always` so `ttm_pool` allocates order-9 (2 MiB) buddy pages automatically.
- **Yocto / Buildroot / custom PID-1 for tok/s:** Adds **~0% steady-state tok/s** and ~0 MiB real RAM over a stripped glibc/systemd base (~150–250 MiB PSS), while custom PID-1 only saves ~1–1.5 s out of a ~20 s NVMe-dominated boot and sacrifices cgroup v2 KFD guardrails.
- **Rolling to newer kernels (7.2 → 7.3 → 7.4) or ROCm 10.x compiler for speed:** Kernel 7.2↔7.3↔7.4 are speed-tied on `gfx1151` (≥6.18.4 is only needed for CWSR). ROCm 10.1-compiled binaries actually measured **~1.5% slower** at 32K prefill than ROCm 7.2.4-compiled binaries; pin AOT `--offload-arch=gfx1151` builds with a private runtime per engine.
- **`hyukudan/strix-halo-usb4-driver` (`USB4STREAM`) for PD:** Hits 41–42 Gb/s raw, but end-to-end PD wall time was flat (16.77 s vs 16.72 s) while blacklisting `thunderbolt_net`. For dual-node speed, **native USB4 RDMA** is the real win; for safe IP/PD, **stock `thunderbolt_net` + MTU 9000 + IRQ tuning** wins.
- **Soft-RoCE (`rdma_rxe`):** Slower than tuned TCP (4–9 Gb/s, 65–133 µs).

---

## 3. Target `strix-os` Architecture (Single-Model Max-Speed Appliance)

1. **OS Base:** Stripped, immutable A/B rootfs (`systemd-sysext` + EROFS) with zero desktop/gaming/audio/Bluetooth, ~150–250 MiB userspace PSS, and atomic rollbacks.
2. **Kernel:** Pinned, minimal Linux 7.3/7.4 with in-tree `amdgpu` (never out-of-tree DKMS). Two boot profiles:
   - **`strix-max` (default pure-GPU):** `amd_iommu=off`, `amd_pstate=active`, `processor.max_cstate=1`, `transparent_hugepage=always`, `ttm.pages_limit` = `ttm.page_pool_size` ≈ `MemTotal - 8 GiB`, `vm.swappiness=0`, `amdgpu.gpu_recovery=1`, optional `isolcpus`/`nohz_full`, plus opt-in **USB4 RDMA** module for `TP=2`.
   - **`strix-safe` (fallback / NPU / USB4-IP):** IOMMU on, stock `thunderbolt_net` over dual Gen3×2 cables with MTU 9000 + `udev` carrier-up rules + IRQ affinity.
3. **KFD Thrash Guardrails:** BIOS fixed UMA at `512 MiB`, 6–8 GiB OS headroom below `ttm.pages_limit`, `vm.swappiness=0`, and cgroup v2 `memory.max` on background services.
4. **Engine & Model Pack:** Self-contained read-only EROFS `sysext` carrying the pinned engine + private ROCm runtime + AOT `gfx1151` `.hsaco` code objects, loading pre-laid-out GPU-aligned weights via `io_uring` + `O_DIRECT` with bounded pinned staging.
