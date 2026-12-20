# Untested Strix Halo (`gfx1151`) Micro-Optimizations & Hacks for Bare-Metal A/B Testing

> **Purpose:** A zero-bias, ranked catalog of Linux kernel, firmware, ROCm/HIP runtime, power/clock, and USB4 interconnect micro-optimizations for AMD Strix Halo (Ryzen AI Max+ 395 / Radeon 8060S, `gfx1151`). Nothing here is dismissed a priori—every item below lacks matched bare-metal A/B measurements on our target appliance and should be empirically benchmarked (`pp512`/`pp2048`, `tg128`, long-context decode, and multi-node RDMA latency/bandwidth) before being accepted or rejected.

---

## Ranking Methodology

Items are ranked into **4 tiers** by:
1. **Claimed or plausible impact** on real LLM inference (decode `tg`, prefill `pp`, tail latency, or multi-node all-reduce).
2. **Ease of A/B testing** (env var / sysfs / kernel cmdline vs. out-of-tree kernel module or custom ROCm build).
3. **Reversibility & blast radius** (safe runtime toggle vs. stability/security trade-off).

---

## Tier 1 — High-Signal / Direct Inference Path (Test First)

### 1. Retained PM4 Command Lists for HIP Graphs (`pwilkin/rocm-systems`)
* **Repo / Flags:** `pwilkin/rocm-systems` (`ilintar-experiments` branch) + `pwilkin/llama.cpp` (`strix-halo` branch)
  ```bash
  ENABLE_RETAINED_PM4=1
  # Optional diagnostic: DEBUG_HIP_GRAPH_PM4=1
  ```
* **Mechanism:** Standard HIP graphs re-encode PM4 command packets on every dispatch. On APUs running MoE or heavily quantized models with many small kernel launches, host-side packet encoding eats measurable wall-clock time. Materializing the PM4 command list once and replaying it cuts dispatch overhead. The companion `llama.cpp` branch also adds a UMA ring buffer (avoiding integrated-memory aliasing races) and wave32-native `TOP_K`.
* **Claimed Gain:** **~3.2% baseline decode (`tg`) speedup** on Strix Halo (e.g., Qwen-class 27B/MoE models) vs. ordinary AQL dispatch; potentially higher on small-active-parameter MoE models where launch overhead dominates.
* **Risk:** Medium — custom userspace ROCr/HIP build; experimental path that could regress or hang on unsupported graph topologies.

### 2. `ROCBLAS_USE_HIPBLASLT=1` + `rocWMMA` Flash-Attention + `PYTORCH_TUNABLEOP_ENABLED=1`
* **Flags / Build:**
  ```bash
  # llama.cpp / GGML HIP
  export ROCBLAS_USE_HIPBLASLT=1
  # Compile with: -DGGML_HIP=ON -DGPU_TARGETS="gfx1151" -DGGML_HIP_ROCWMMA_FATTN=ON

  # PyTorch / vLLM / SGLang
  export PYTORCH_TUNABLEOP_ENABLED=1
  export TORCH_ROCM_AOTRITON_ENABLE_EXPERIMENTAL=1
  export MIOPEN_FIND_MODE=2
  ```
* **Mechanism:** Forces GEMMs through `gfx1151`-tuned `hipBLASLt` kernels instead of legacy `rocBLAS` fallbacks, enables `rocWMMA` flash-attention for long-context decode, and autotunes GEMM kernel selection per tensor shape on the 40-CU integrated layout.
* **Claimed Gain:** Up to **2–3x prefill (`pp512`)** when `hipBLASLt` was previously bypassed (e.g., ~350 -> ~1,000 tok/s on 7B–8B); prevents long-context decode cliff with `rocWMMA`; `TunableOp` recovers double-digit % on non-standard shapes in PyTorch/vLLM.
* **Risk:** Low — pure runtime/build flags. `TunableOp` incurs a one-time warmup/tuning pass (cache results to disk).

### 3. TheRock / ROCm 10.2 Native `gfx1151` Stack + AITER Kernels
* **Source:** AMD TheRock modular ROCm 10.2+ (`gfx1151` target pack) + vLLM/SGLang AITER auto-compiled kernels.
* **Mechanism:** Native RDNA 3.5 (`gfx1151`) kernel packs and updated LLVM/AMDGPU codegen + AITER (AMD AI Tensor Engine) kernels, eliminating `HSA_OVERRIDE_GFX_VERSION` shims and older compiler scheduling inefficiencies.
* **Claimed Gain:** Unmeasured on our baseline; compiler + library updates across ROCm 7.2 -> 10.2 frequently shift both prefill and decode by **5–15%** depending on model/quant.
* **Risk:** Low-to-Medium — requires matching modern kernel (6.18.4+ / 7.x) and updated `linux-firmware` (MES `0x86`+) to avoid VGPR/CWSR mismatches.

### 4. GPU & CPU Power / Clock Locking (`power_dpm_force_performance_level`, `ryzenadj`, `tuned`)
* **Sysfs / Commands:**
  ```bash
  # Lock GPU DPM to high (eliminates ramp-up/downclocking between token bursts)
  echo high | sudo tee /sys/class/drm/card*/device/power_dpm_force_performance_level

  # CPU governor + EPP
  # Kernel cmdline: amd_pstate=active
  echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor
  echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference

  # Framework Desktop / Strix Halo TDP envelope (subject to BIOS-locked ceiling)
  sudo ryzenadj --stapm-limit=120000 --fast-limit=160000 --slow-limit=140000

  # Or tuned profile used by Framework community:
  sudo tuned-adm profile accelerator-performance
  ```
* **Mechanism:** Eliminates DPM clock-ramp latency on short prompts/bursty decode and ensures sustained STAPM/PPT power delivery under continuous load.
* **Claimed Gain:** Noticeable reduction in **TTFT (time-to-first-token)** and **inter-token latency jitter**; higher sustained prefill clocks if BIOS defaults throttle below 120W STAPM / 140W slow PPT.
* **Risk:** Low — higher idle power and fan noise; `ryzenadj` cannot exceed hardcoded BIOS safety limits.

---

## Tier 2 — Untested `amdgpu` / KFD / IOMMU Kernel Flags (Easy Boot-Time A/B)

### 5. `amd_iommu=off` vs. `iommu=pt`
* **Kernel Cmdline:** Test 3-way: default (IOMMU on) vs. `iommu=pt` vs. `amd_iommu=off`.
* **Mechanism:** Bypasses DMA remapping / IOTLB misses on unified-memory transfers and USB4/PCIe DMA. Framework Desktop / Strix Halo community reports slight memory-bandwidth (MBW) and prefill gains with `amd_iommu=off`, while `iommu=pt` preserves virtualization/DMA isolation for devices that need it.
* **Claimed Gain:** **1–5%** memory bandwidth / prefill throughput in synthetic and LLM workloads; lower USB4 DMA latency.
* **Risk:** Low for `iommu=pt`; Medium for `amd_iommu=off` (disables DMA protection and VFIO/SR-IOV virtualization).

### 6. `amdgpu.cwsr_enable=0` (Disable Context Wave Save/Restore)
* **Kernel Cmdline:** `amdgpu.cwsr_enable=0`
* **Mechanism:** Disables compute wavefront preemption / save-restore state management in KFD. On a dedicated single-tenant LLM appliance, preemption overhead and CWSR control-stack management may be pure overhead.
* **Claimed Gain:** Unknown for throughput (potentially **0–2%** dispatch/scheduler latency reduction); historically also used to bypass KFD/VGPR hang classes.
* **Risk:** Medium — disables compute preemption; a runaway shader can hang the GPU until reset rather than being preempted cleanly.

### 7. `amdgpu.mcbp=0` (Disable Mid-Command Buffer Preemption)
* **Kernel Cmdline:** `amdgpu.mcbp=0`
* **Mechanism:** Disables mid-command-buffer preemption on the graphics/compute rings.
* **Claimed Gain:** Unknown — potential reduction in ring-level scheduling overhead and fence latency on dedicated headless compute.
* **Risk:** Low-to-Medium — only relevant if sharing GPU with a desktop compositor (non-issue on headless appliance).

### 8. `amdgpu.ppfeaturemask=0xffffffff` (or `0xfffd7fff`)
* **Kernel Cmdline:** `amdgpu.ppfeaturemask=0xffffffff`
* **Mechanism:** Unlocks all PowerPlay DPM feature bits in `amdgpu` (including overdrive/clock controls where supported by SMU firmware). `0xfffd7fff` disables specific power-gating/stutter features that can introduce latency spikes.
* **Claimed Gain:** Enables finer clock/voltage/power-state control; may reduce micro-stutters in token generation.
* **Risk:** Medium — enabling unsupported SMU feature bits on an APU can cause instability or SMU hangs; test carefully with fallback boot entry.

### 9. `amdgpu.noretry=0` vs. `amdgpu.noretry=1`
* **Kernel Cmdline:** `amdgpu.noretry=0` (or `1`)
* **Mechanism:** Controls whether the GPU VM retries page faults (needed for demand-paged SVM/XNACK) or faults immediately.
* **Claimed Gain:** Primarily stability/fault-handling, but worth checking if page-fault retry paths add overhead on unified memory allocations.
* **Risk:** Low — if `noretry=1` breaks an SVM workload, it fails loudly and immediately.

### 10. BIOS UMA Frame Buffer Size (512MB Minimal UMA + Full GTT vs. Large Static UMA)
* **Config:** BIOS UMA = `512MB` + `amdgpu.gttsize=131072 ttm.pages_limit=33554432` vs. BIOS UMA = `64GB`/`96GB`.
* **Mechanism:** On Strix Halo, both UMA and GTT back onto the exact same 256-bit LPDDR5X-8000 bus. However, static UMA vs. GTT page-table mapping (and hugepage backing) can differ in TLB pressure and allocation overhead.
* **Claimed Gain:** Framework / `strixhalo.wiki` community recommends 512MB UMA + full GTT for flexibility (~115GB+ usable on 128GB), but matched A/B testing of `512MB UMA + GTT` vs. `large static UMA` for raw `tg`/`pp` bandwidth is rarely measured rigorously.
* **Risk:** Low — BIOS setting change; large static UMA starves Linux page cache/host RAM.

---

## Tier 3 — HSA Runtime & Host OS Micro-Hacks (Instant Runtime A/B)

### 11. `HSA_ENABLE_SDMA=0`
* **Env Var:** `HSA_ENABLE_SDMA=0`
* **Mechanism:** Forces ROCr/HIP to bypass the System DMA (SDMA) engines and use compute-shader blits for host-to-device / device-to-device memory copies. On unified-memory APUs where "host" and "device" share physical LPDDR5X, SDMA vs. compute-blit bandwidth and launch latency can differ materially.
* **Claimed Gain:** Unmeasured on `gfx1151` — could either help (lower copy latency / higher peak copy bandwidth via 40 CUs) or hurt (contends with compute). Classic A/B candidate.
* **Risk:** Very Low — single env var.

### 12. `HSA_USE_SVM=0`
* **Env Var:** `HSA_USE_SVM=0`
* **Mechanism:** Disables Shared Virtual Memory (SVM) path in the HSA runtime, forcing explicit GTT/VRAM allocation paths.
* **Claimed Gain:** Avoids SVM page-migration/coherence overhead where runtimes don't need fine-grained CPU/GPU pointer sharing.
* **Risk:** Very Low — single env var (may break workloads that explicitly require `hipMallocManaged`).

### 13. `ROCR_VISIBLE_DEVICES=0` + CPU/Memory Hygiene (`transparent_hugepage`, `processor.max_cstate=1`, `pcie_aspm=off`)
* **Config:**
  ```bash
  export ROCR_VISIBLE_DEVICES=0
  # Kernel cmdline: processor.max_cstate=1 pcie_aspm=off
  # Sysfs: transparent_hugepage/enabled = always vs madvise
  ```
* **Mechanism:** Prevents deep CPU C-state wakeup latency during GPU-CPU synchronization (doorbells, sampling, token streaming) and tests whether THP reduces TLB misses on 50–100GB model mappings.
* **Claimed Gain:** Lower inter-token latency variance and faster host-side sampling/dispatch; THP can measurably reduce TLB walk overhead on large GTT mappings.
* **Risk:** Very Low — higher idle power with `max_cstate=1`.

---

## Tier 4 — Bleeding-Edge Kernel, Firmware & USB4 RDMA Interconnect

### 14. `linux-firmware` MES (`0x86`+) & `amd-staging-drm-next` / Linux 7.4+
* **Source:** Upstream `linux-firmware` (MES `0x86` or newer) + `amd-staging-drm-next` / Linux 7.x.
* **Mechanism:** Fixes MES `0x83` page-fault regressions, updates KFD/CWSR/UserQ scheduling, and includes newer RDNA 3.5 UMA prefill-latency fixes.
* **Claimed Gain:** Stability + elimination of UMA prefill regressions; potential scheduler latency improvements from newer MES/UserQ paths.
* **Risk:** Medium — bleeding-edge kernel/firmware; keep a known-good LTS/6.18.4+ fallback entry.

### 15. USB4 Direct-DMA / RDMA Tuning (`strix-halo-usb4-driver`, `Donnerkeule`, `OdinLink`)
* **Sources & Tunables:**
  * **Baseline `thunderbolt_net` tuning:** `mtu 9000`, `usb4_dma_protection=off iommu=pt pcie_aspm=off processor.max_cstate=1` (breaks ~8–11 Gbps TCP ceiling only slightly; mainly cuts jitter).
  * **`strix-halo-usb4-driver` (USB4STREAM / GPU-to-GPU DMA-BUF):** ~43 Gbps, ~8 µs RTT. Tunables: `thunderbolt_stream.spin_us=25`, `thunderbolt_stream.rx_napi`.
  * **`thunderbolt-ibverbs` / `Donnerkeule`:** Dual-cable striping up to ~95 Gbps bidirectional, ~7 µs latency. Tunables (`TBV_DEV_PARAMS=1`): `dmabuf_batch_doorbell`, `dmabuf_post_burst`, `nhi_interrupt_throttle_ns`.
  * **`OdinLink` (`odl_tb5`):** `odl_ring_size=1024` (avoids `-ENOMEM` on tight `CmaTotal`).
* **Claimed Gain:** **4x–8x interconnect bandwidth** (11 Gbps -> 43–95 Gbps) and **~10x lower latency** (~100 µs -> ~7–8 µs) for tensor-parallel multi-node inference.
* **Risk:** High — out-of-tree kernel modules targeting Linux 7.2/7.3+; requires dedicated cluster testing.

---

## Recommended Bare-Metal A/B Test Protocol

To avoid noise and confirmation bias:
1. **Lock a reproducible baseline** (fixed model, e.g., 1 dense 8B/27B + 1 MoE 30B-A3B, fixed prompt lengths `pp512`/`pp2048`, fixed decode `tg128`, 3 warmup runs + 5 timed runs, reporting median + p95).
2. **Change ONE variable at a time** (Tier 3 env vars first -> Tier 1 runtime/power -> Tier 2 kernel cmdline -> Tier 4 kernel/USB4).
3. **Log both speed and stability:** record `pp` tok/s, `tg` tok/s, TTFT, power draw (W), peak GPU/junction temp, and any `dmesg` `amdgpu`/KFD warnings.
4. **Keep only proven wins** (e.g., >1% reproducible gain or measurable tail-latency/stability improvement) in the `strix-os` default image.
