# Upstream ROCm, TheRock, Kernel & Compiler Bleeding-Edge Sweep (`gfx1151` / Strix Halo)

**Scope:** Late-2026 upstream sweep across `ROCm/TheRock` (10.0 / 10.1 / 10.2), `ROCm/rocm-libraries`, `ROCm/rocm-systems`, `ROCR-Runtime`, `hipBLASLt`, `rocBLAS`, `AITER`, `llvm/llvm-project` (AMDGPU `gfx1151`), `amd-staging-drm-next` / `drm-next`, and Strix Halo community engines/forks.  
**Goal:** Separate verified `gfx1151` LLM inference speedups (and which engine class they actually help) from hype, regressions, or older news, and set concrete Phase 3 pin/skip recommendations.

---

## Executive Summary

There is **no single unmerged upstream Linux kernel or TheRock 10.1/10.2 "magic bullet"** that automatically accelerates custom-HIP inference engines (like Crucible or StrixFold) on Strix Halo. In fact, **compiling with TheRock 10.1/10.2 currently regresses `gfx1151` performance** (mildly on Linux, ~1.5% slower at 32K prefill vs. ROCm 7.2.4; severely on Windows, ~50× slower with TDR resets in `ROCm/TheRock#9564`).

The **real, verified late-2026 speedups** on `gfx1151` come from **four distinct layers**—most of which apply to **library/PyTorch/vLLM/`llama.cpp` stacks** rather than hand-written HIP engines, with one notable **experimental ROCr/HIP runtime fork** (Retained PM4 HIP graphs) that could matter for MoE decode:

| Finding | Verified Speedup | Engine Applicability | Upstream Status | Phase 3 Action |
|---|---|---|---|---|
| **Retained PM4 HIP Graphs** (`pwilkin/rocm-systems`, `ENABLE_RETAINED_PM4=1`) | Eliminates per-launch host PM4 re-encoding overhead on small-dispatch MoE graphs | `llama.cpp`, custom HIP engines using HIP graphs | **Experimental fork** (not in upstream ROCr/TheRock) | **Track / optional A/B**; do **not** pin as default |
| **`hipBLASLt` + Heuristic / `TunableOp`** (`ROCBLAS_USE_HIPBLASLT=1`, `PYTORCH_TUNABLEOP_ENABLED=1`) | 6×–89× vs. baseline `hipBLAS` on large FP16 GEMMs; +2.6× on FP32 4096³ by bypassing suboptimal heuristic rank-0 | `vLLM`, PyTorch, `rocBLAS`/`hipBLASLt`-backed engines (**not** hand-written HIP kernels) | **Upstream** (ROCm 7.2+ / TheRock) | **Enable by default** for any PyTorch/vLLM/BLAS-backed engine |
| **`AITER` / `AOTriton` `gfx1151` gate bypass** (removing `on_gfx9()` checks) | Multi-fold attention / MoE / RMSNorm speedups vs. fallback paths | `vLLM` / PyTorch stacks (**not** Crucible/StrixFold/`llama.cpp`) | Partially upstreamed; some `on_gfx9()` gates remain in framework glue | **Apply only if shipping vLLM/PyTorch** |
| **Engine-level `gfx1151` kernels** (`llama.cpp` PR #26856 native BF16 KV; `warpgrid` v0.9.3 wave32 WMMA + FP8 KV) | +10–15% prefill (`llama.cpp` BF16 KV); ~76 tok/s decode / ~1,317 tok/s 37K prefill (`warpgrid` Qwen4-35B-A3B NVFP4) | Engine-specific (`llama.cpp`, `warpgrid`) | **Merged in engine repos** (runs on ROCm 7.2) | **Pull latest engine releases**; no bleeding-edge ROCm required |
| **`HSA_USE_SVM=0`** (disabling Shared Virtual Memory thrashing) | 2×–3× speedup + eliminates ring timeouts on heavy UMA/multimodal pipelines | ComfyUI / PyTorch / heavy UMA allocations (test before enabling for LLM-only) | Runtime env flag (ROCm 7.2+) | **Document / profile**; do not blindly set globally without LLM A/B |
| **LLVM AMDGPU `gfx1151` codegen** (`llvm/llvm-project#219248`) | **Known gap (not yet fixed):** 3.2× slower packed-int codegen vs. RADV/ACO due to scheduling/`s_waitcnt`/occupancy | All HIP/LLVM-compiled `gfx1151` kernels | **Open upstream issue** | **Watch upstream LLVM**; explains why ROCm 7.2.4 vs. 10.1 compiler A/B matters |
| **Kernel `amd-staging-drm-next` / `drm-next`** | **~0% raw tok/s gain** above Linux 6.18.4 / 7.2+; stability & CWSR/KFD fixes only | All engines | Mainline Linux ≥6.18.4 (7.2–7.4 recommended) | **Skip `amd-staging-drm-next`**; stay on stable mainline ≥6.18.4 (7.2–7.4) |

---

## 1. Upstream ROCm / TheRock (7.2.4 vs. 10.0 / 10.1 / 10.2)

- **No automatic Linux speedup from TheRock 10.1/10.2:**
  - Direct A/B testing on `gfx1151` shows compiling with **ROCm/TheRock 10.1 is ~1.5% slower at 32K prefill** than **ROCm 7.2.4**.
  - `ROCm/TheRock#9564` documents a severe **~50× regression** on `gfx1151` when compiling HIP code with TheRock `10.1.0` / `10.2.0` nightlies vs. `10.0.0` (reported on Windows with repeated TDR resets, but confirming active `gfx1151` compiler/runtime churn in 10.1/10.2).
- **ROCR-Runtime `AsyncEventsLoop` busy-spin:**
  - Certain preview/bundled ROCr builds on `gfx1151` leave the `AsyncEventsLoop` thread spinning at 100% of a CPU core after GPU work. Pinning a clean release-channel ROCr build avoids this idle-power and host-contention regression.
- **Takeaway for `strix-os`:** Keep the **compiler/runtime split**—compile `gfx1151` HIP engines with **ROCm 7.2.4** (single-arch `--offload-arch=gfx1151`) and only upgrade the pinned runtime after a clean A/B benchmark on target hardware.

---

## 2. Unmerged / Bleeding-Edge Runtime & Compiler Work

### A. Retained PM4 Command Lists for HIP Graphs (`pwilkin/rocm-systems`)
- **What it is:** An experimental user-space fork of ROCr/CLR/HIP introducing vendor extensions (`hsa_ven_amd_graph_command_list_create`, `_materialize_packet`, `ENABLE_RETAINED_PM4=1`) that materialize PM4 hardware command lists once and replay them across HIP graph launches instead of re-encoding packets on the host CPU every launch.
- **Why it matters:** Quantized Mixture-of-Experts (MoE) decode passes consist of many tiny dispatches where host-side packet construction bottlenecks APU decode latency.
- **Status:** Experimental fork, **not merged** into upstream `ROCm/ROCR-Runtime` or `ROCm/TheRock`. Worth tracking and benchmarking in a future lab pass, but **not safe to ship** as the default appliance runtime.

### B. LLVM AMDGPU `gfx1151` Codegen Gap (`llvm/llvm-project#219248`)
- **What it is:** An open upstream LLVM issue documenting that LLVM's AMDGPU backend generates packed-integer/dequantization code up to **3.2× slower than Mesa RADV/ACO** on `gfx1151`, even when emitting identical instructions—caused by instruction scheduling, `s_waitcnt` placement, address generation, and register occupancy/pressure, plus missed `VOPD` dual-issue pairing (`GCNCreateVOPD`) for certain `bf16`/`f16` dot products.
- **Why it matters:** This is the real upstream compiler bottleneck for custom-HIP/LLVM engines on `gfx1151`. Until patches land and are validated, chasing bleeding-edge LLVM nightlies is speculative.

---

## 3. Library & Engine-Layer Speedups (Real, Verified, Already Available on ROCm 7.2+)

These are the changes most likely behind community "huge Strix Halo ROCm speedup" reports—**none of them require an unmerged Linux kernel or TheRock 10.2**:

1. **`hipBLASLt` + `PYTORCH_TUNABLEOP_ENABLED=1`:**
   - Forcing `ROCBLAS_USE_HIPBLASLT=1` avoids slow `rocBLAS` fallbacks on RDNA 3.5 (6×–89× faster FP16 GEMMs on large shapes).
   - `hipblasLtMatmulAlgoGetHeuristic` has a known `gfx1151` FP32 heuristic bug (rank-0 delivers ~3.9 TFLOP/s vs. rank-3 delivering ~10.1 TFLOP/s on 4096³—a **2.6× speedup**). `PYTORCH_TUNABLEOP_ENABLED=1` bypasses this automatically for PyTorch/vLLM workloads.
   - *Applicability:* Helps PyTorch/vLLM/BLAS-backed engines; **bypassed** by hand-written HIP kernels (Crucible, StrixFold).
2. **`AITER` / `AOTriton` on `gfx1151`:**
   - Removing hardcoded `on_gfx9()` checks in vLLM/PyTorch glue unlocks AMD's fused attention, MoE, and RMSNorm kernels on `gfx1151`, delivering multi-fold speedups over fallback paths.
   - *Applicability:* PyTorch/vLLM only.
3. **Engine-Specific `gfx1151` Optimizations:**
   - **`llama.cpp` PR #26856:** Native BF16 KV cache Flash Attention on ROCm eliminates F16 conversion overhead (**+10–15% prefill** on Strix Halo, decode parity with F16).
   - **`warpgrid` v0.9.3:** Native `gfx1151` wave32 WMMA prefill, UMA auto-sizing, fused NVFP4 shared expert, and FP8 KV cache on standard **ROCm 7.2** (~76.1 tok/s decode, ~1,317 tok/s 37K prefill on Qwen4-35B-A3B NVFP4; up to 31× faster 64K prefill vs. unoptimized baselines).
4. **Unified Memory Flag (`HSA_USE_SVM=0`):**
   - Prevents SVM CPU/GPU thrashing and ring timeouts under heavy UMA pressure (2×–3× speedups reported in ComfyUI/HunyuanVideo). Should be A/B tested on LLM workloads before enabling globally.

---

## 4. Kernel (`amd-staging-drm-next` / `drm-next` / KFD)

- **No hidden kernel-side inference speedup:** Mainline Linux ≥6.18.4 (recommended 7.2–7.4) already includes the critical `gfx1151` KFD/CWSR topology exports (`cwsr_size`, `ctl_stack_size`), VGPR fixes, and dynamic GTT/TTM support.
- Adjacent-kernel tests on Strix Halo show flat tokens/s (~0.02% delta). Carrying `amd-staging-drm-next` adds regression risk with no verified inference throughput gain.
- The only large kernel-level speed lever remains the existing boot parameter **`amd_iommu=off`** (+3–9% prefill, +1–4% decode, lower USB4 RDMA latency).

---

## 5. Concrete Phase 3 Build Recommendations

1. **Pin ROCm 7.2.4 (compiler + clean release ROCr) as the Phase 3 baseline:** Do **not** jump to TheRock 10.1/10.2 nightlies until `gfx1151` compiler regressions (`ROCm/TheRock#9564` and the Linux 1.5% prefill regression) are resolved and verified via A/B.
2. **Stay on stable mainline Linux (7.2–7.4, floor ≥6.18.4):** Skip `amd-staging-drm-next` and `drm-next` for Phase 3; they add churn without raw tokens/s gains.
3. **Keep engine updates decoupled from OS/ROCm updates:** Pull the latest `gfx1151`-tuned engine releases (`Crucible`, `StrixFold`, `llama.cpp` with PR #26856, or `warpgrid` v0.9.3+) compiled AOT with `--offload-arch=gfx1151`.
4. **Ship conditional library env defaults:** For any PyTorch/vLLM/BLAS-backed profile, set `ROCBLAS_USE_HIPBLASLT=1` and `PYTORCH_TUNABLEOP_ENABLED=1` (with pre-warmed tuning caches). Do not set `HSA_USE_SVM=0` globally for LLMs without an A/B check.
5. **Defer experimental forks to a post-Phase 3 lab track:** Watch `pwilkin/rocm-systems` (Retained PM4 HIP graphs) and `llvm/llvm-project#219248` (AMDGPU `gfx1151` packed-int scheduling), but keep them out of the initial public appliance build.
