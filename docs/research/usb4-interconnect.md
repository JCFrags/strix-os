# USB4 / Thunderbolt Interconnect Research for Dual AMD Strix Halo Inference

> **Scope:** Maximum single-model, single-engine inference speed across two AMD Strix Halo (`gfx1151`, 128 GiB LPDDR5X-8000) nodes connected via dual 40 Gb/s USB4 cables.  
> **Workloads evaluated:** Tensor Parallelism (`TP=2`, e.g., Qwen Q8 MTP), Per-Layer Width Split (StrixFold / DeepSeek), and Prefill-Decode Disaggregation (PD).

---

## 1. Executive Summary & Winning Strategy

There is **no single interconnect that wins every workload**, because **latency-bound** (`TP=2` all-reduce) and **bandwidth-bound** (PD KV-cache handoff / StrixFold) workloads stress the USB4 link differently:

1. **Default / Appliance Baseline (`strix-os` stock boot):**  
   **Stock `thunderbolt_net` over dual cables + MTU 9000 + IRQ affinity + CPU C-state/wake tuning** (plus MPTCP or dual-socket striping for bulk transfers).
   - **Why:** Works on stock Linux 7.2/7.3+ with **IOMMU enabled** (preserving DMA isolation and NPU access), preserves full IP networking over USB4, and delivers **+4.9%** end-to-end `tg128` speedup on RPC/split inference from MTU/IRQ/CPU tuning alone.
   - **Caveat:** ~9–10 Gb/s per cable (~19 Gb/s combined TCP) and ~65 µs 16 KiB exchange latency. Sufficient for StrixFold and PD (where link wait is <3% of total wall time), but leaves **+23% tok/s** on the table for latency-sensitive `TP=2` decode.

2. **Maximum-Speed `TP=2` Interconnect (Opt-in `strix-os` Performance Profile):**  
   **Native USB4 RDMA (`thunderbolt-ibverbs` / `donnerkeule` / `strix-rdma`)** — direct NHI DMA-ring verbs bypassing `thunderbolt_net` entirely.
   - **Why:** Cuts 16 KiB exchange latency from **65 µs → 28 µs** (small-packet one-way **~6–8 µs**) and scales dual-cable RDMA bandwidth to **61–75 Gb/s** (up to ~95 Gb/s bidirectional aggregate).
   - **Measured `tok/s` impact:** **+23% decode speedup** on dual-node Qwen Q8 MTP (`34.7 → 42.8 tok/s`).
   - **Caveats:** Requires **IOMMU off** (`amd_iommu=off`, which also yields +3–9% prefill / +1–4% decode across all engines, but disables DMA isolation and NPU), displaces `thunderbolt_net` on the RDMA cables (keep management on Ethernet), and requires an out-of-tree kernel module (GPL-2.0).

3. **Keep Out of Default ISO (Lab-Only / Park):**
   - **`hyukudan/strix-halo-usb4-driver` (`USB4STREAM` + experimental GPU DMA-BUF):** Proven **41–42 Gb/s** bulk throughput across 4 streams (2 per cable) with IOMMU on, cutting cold PD KV-cache wire time in half (~251 ms → ~119 ms). However, **end-to-end PD wall time was flat** (16.90 s vs 16.83 s; 16.77 s vs 16.72 s), it displaces `thunderbolt_net`, has no silent TCP fallback, and the GPU DMA-BUF series is experimental/unproven on production kernels.
   - **Soft-RoCE (`rdma_rxe`) over `thunderbolt_net`:** Strictly worse than both stock TCP and native USB4 RDMA (4–9 Gb/s, 65–133 µs latency, high CPU overhead).
   - **H2H Runtime Module / Gen3 Retrain:** Useful only if a board's BIOS lacks Host-to-Host (H2H) policy or falls back to Gen2 (10 Gb/s × 2). On BIOS/boards that already train Gen3×2 (40 Gb/s) per cable, H2H+Gen3 retrain only adds **+1–3% decode / +6% prefill** upper bound on StrixFold.

---

## 2. Interconnect Comparison Matrix

| Approach / Repo | Transport Layer | Measured Bandwidth (2 Cables) | Measured Latency | IOMMU Requirement | Stability & Kernel | End-to-End Inference Impact |
|---|---|---|---|---|---|---|
| **Stock `thunderbolt_net` + MTU 9000 + IRQ/CPU wake** | Kernel IP/TCP (dual sockets or MPTCP) | ~19 Gb/s combined (~9–10 Gb/s/cable) | ~65 µs (16 KiB) / ~500 µs (ICMP) | **IOMMU On** (works with Off too) | **High** (mainline Linux 7.x; preserves USB4 IP) | **Baseline.** MTU/IRQ/CPU tuning adds **+4.9%** on RPC `tg128`. Dual cables vs single: **+6–7% decode, +14–16% prefill** on StrixFold. |
| **Soft-RoCE (`rdma_rxe`) over `thunderbolt_net`** | Software RoCEv2 over IP | 4–9 Gb/s per rail | 65–133 µs | IOMMU On | Medium (mainline, high CPU overhead) | **Negative / worse than TCP.** CPU packet emulation bottlenecks both bandwidth and latency. |
| **H2H Runtime Module + Gen3 Retrain** (AXB35-02 / Bosgame BIOS fix) | PCIe/USB4 router policy + `thunderbolt_net` | 19 → 51 Gb/s TCP (30.2 Gb/s/cable) | Unchanged (~65 µs) | IOMMU On | **Board-specific** (requires stripping power-limit paths; risk of router lock) | **+1–3% decode, +6% prefill** on StrixFold (upper bound). Only needed if BIOS lacks H2H or ports drop to Gen2. |
| **`hyukudan/strix-halo-usb4-driver` (`USB4STREAM`)** | Out-of-tree `/dev/tbstreamN` char devs (49 stable patches) | **41.0–42.0 Gb/s** (4 streams, 2/cable; 19 Gb/s on 2 streams) | ~8 µs RTT (synthetic) | **IOMMU On** (28 groups, translated) | **Lab-grade** (custom Linux 7.3 kernel; blacklists `thunderbolt_net`; no TCP fallback) | **PD KV handoff:** 251 ms → 119 ms cold FP16, 162 ms → 76 ms Q8. **End-to-end PD wall time: ~0% gain** (16.77 s vs 16.72 s). |
| **`hyukudan` GPU DMA-BUF Extension** (`strix_gpu_stream.h`) | Direct GPU-to-GPU DMA-BUF over USB4 | Unverified in production | Unverified | Typically requires IOMMU tuning / off | **Experimental** (explicitly excluded from lab builds) | Unproven; requires synchronized custom kernel + UAPI + engine patches. |
| **Native USB4 RDMA** (`hellas-ai/thunderbolt-ibverbs`, `neuhaus/donnerkeule`, `jyatesdotdev/strix-rdma`) | Direct NHI DMA-ring InfiniBand verbs | **61–75 Gb/s** uni / **~95 Gb/s** bidi aggregate (4 rails) | **28 µs** (16 KiB) / **6–8 µs** small-packet one-way | **IOMMU Off** (`amd_iommu=off`) | **Experimental / Active** (out-of-tree GPL-2.0 module; displaces `thunderbolt_net` per cable) | **+23% decode** on Qwen Q8 MTP `TP=2` (**34.7 → 42.8 tok/s**). Best single-model dual-box `TP=2` path. |
| **`Geramy/OdinLink-Five`** | RCCL/NCCL + `ibverbs` plugin | Targets USB4v2 / TB5 (80 Gb/s+) | Low µs | Depends on underlying verbs driver | Early / TB5-focused | Relevant for future TB5/USB4v2 hardware; Strix Halo is USB4v1 (40 Gb/s). |

---

## 3. Deep-Dive Findings by Workload

### A. Tensor Parallelism (`TP=2`, e.g., Qwen Q8 MTP) — **Latency-Bound**
- Every transformer layer requires small all-reduce synchronizations (typically 8–32 KiB per step).
- **Bottleneck:** Round-trip latency, not bulk throughput.
- **Evidence:** Switching from TCP (`65 µs` 16 KiB exchange) to native USB4 RDMA (`28 µs` 16 KiB exchange) lifted Qwen Q8 MTP `TP=2` from **34.7 → 42.8 tok/s (+23%)** on dual Strix Halo nodes (with `amd_iommu=off`).
- **Takeaway:** If `strix-os` targets maximum single-model `TP=2` speed, shipping an opt-in **RDMA + `amd_iommu=off` boot profile** (using `donnerkeule` / `thunderbolt-ibverbs` + Ethernet management) is the only interconnect change that delivers a double-digit `tok/s` gain.

### B. Per-Layer Width Split (StrixFold / Large MoE) — **Moderately Bandwidth-Bound**
- **Dual cables vs. single cable:** Using both USB4 cables is mandatory — dropping to one cable costs **−6–7% decode** and **−14–16% prefill**.
- **Link speed ceiling:** Boosting TCP from 19 Gb/s to 51 Gb/s (via H2H + Gen3 retrain) only moved StrixFold by **+1–3% decode** and **+6% prefill** (mixed 56.3 → 58.2 tok/s).
- **Takeaway:** Stock dual-cable `thunderbolt_net` with MTU 9000 + IRQ/CPU wake tuning already captures >95% of achievable StrixFold speed without custom kernels.

### C. Prefill-Decode Disaggregation (PD) — **Bulk KV-Cache Handoff**
- **Controlled lab evidence (`USB4STREAM` vs. dual TCP on 22.8K-token prompts):**
  - Cold FP16 handoff (~571 MB): **250.92 ms (TCP) → 119.31 ms (4-stream USB4STREAM)** (52% wire reduction).
  - Cold Q8 handoff (~352 MB): **162.38 ms (TCP) → 76.38 ms (4-stream USB4STREAM)**.
  - Delta handoff (128-token edit): **124.01 ms → 106.96 ms (FP16)**; **88.86 ms → 64.33 ms (Q8)**.
  - **End-to-end wall time:** Fixed foreground schedule was **16.90 s vs. 16.83 s** (FP16) and **16.77 s vs. 16.72 s** (12-slot Q8) — **statistically flat**, because ~130 ms of wire savings is dwarfed by ~5 s of model compute and queueing.
- **Takeaway:** Do **not** ship a custom `USB4STREAM` kernel for PD. Prefix-check delta avoidance in software + stock dual-cable TCP is cleaner, keeps USB4 IP intact, and matches end-to-end wall time.

---

## 4. Hardware & OS Constraints for `strix-os`

1. **IOMMU Trade-off (`amd_iommu=off` vs. `on`):**
   - `amd_iommu=off` alone gives **+3–9% prefill** and **+1–4% decode** on every inference engine, and is currently required for the fastest USB4 RDMA drivers (`donnerkeule` / `thunderbolt-ibverbs`).
   - However, turning IOMMU off disables DMA isolation and breaks the AMD NPU (`/dev/accel`).
   - **Recommendation:** Expose two GRUB/systemd-boot profiles in `strix-os`:
     - **`strix-os` (Default / Safe):** IOMMU on, stock Linux 7.x, `thunderbolt_net` dual-cable + MTU 9000 + IRQ pinning + CPU wake tuning.
     - **`strix-os-rdma` (Max-Speed `TP=2`):** `amd_iommu=off`, `thunderbolt_net` blacklisted on data cables, native USB4 RDMA module (`donnerkeule` / `thunderbolt-ibverbs`) loaded, management pinned to Ethernet (`eno1`).
2. **Ring Exhaustion & Management Plane:**
   - AMD Strix Halo USB4 host routers have limited E2E DMA rings. Running `thunderbolt_net` concurrently with raw RDMA or `USB4STREAM` on the same cable wedges rings.
   - Always keep SSH/control/orchestration traffic on dedicated Ethernet (1/2.5 GbE) when using raw USB4 DMA/RDMA modes.
3. **Link-Training & Startup Race Conditions:**
   - Dual USB4 interfaces (`thunderbolt0`, `thunderbolt1`) can enumerate asynchronously after boot, causing static MPTCP endpoint or RDMA setup scripts to fail if run too early. `strix-os` should use `udev` rules triggered on `thunderbolt*` carrier-up events rather than one-shot boot units.
   - Verify both cables train at **Gen3×2 (20 Gb/s × 2 lanes = 40 Gb/s)** on boot; surface a health-check warning if either link falls back to Gen2 (10 Gb/s × 2).
