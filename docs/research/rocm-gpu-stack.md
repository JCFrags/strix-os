# ROCm/HIP, GPU Driver, Compiler & Power/Thermal Stack for `strix-os` (`gfx1151`)

**Target:** Maximum single-model, single-engine local LLM inference speed on AMD Strix Halo (Ryzen AI Max / Max+ 395, Radeon 8060S, `gfx1151`, 128 GiB LPDDR5X-8000 unified memory).

---

## 1. ROCm 7.2.4 vs. TheRock 10.0 / 10.1 / 10.2

### Compiler vs. Runtime Split
The compiler that builds GPU code objects and the runtime that loads/executes them are independent variables on `gfx1151`:
- **Compiler speed:** Crucible's direct A/B comparison on `gfx1151` shows that compiling with **ROCm 10.1 produces a ~1.5% slower binary at 32K prefill** than compiling with **ROCm 7.2.4** (the shipped Crucible `gfx1151` binary is compiled with 7.2.4 and runs on both 7.2.4 and 10.1).
- **Runtime speed:** A clean runtime-only A/B (same 7.2.4-compiled binary on 7.2.4 vs. 10.1 runtime) has not yet established an automatic tokens/s uplift. For engines using hand-written HIP kernels (Crucible, StrixFold, custom EXL3/GGUF kernels), newer rocBLAS/hipBLASLt/MIOpen library kernels in 10.x are often bypassed entirely.
- **SDK layout & versions:** TheRock 10.x introduces versioned per-architecture SDK bundles (`gfx1151`), shipping HIP 7.15 (in 10.0) and HIP 7.16 (in 10.1), plus updated ROCr/KFD queue-save sizing and vLLM 0.32 support (10.2.0). AMD's 10.1 RDNA 3.5 matrix marks both **7.2.4 and 10.1 prebuilt binaries stable on generic Linux ≥6.18.4**.

### Pre-Compiled Code Objects & Cold-Start Elimination
- **Single-arch AOT compilation:** Ship engine binaries compiled explicitly with `--offload-arch=gfx1151` (single-architecture HSA/HIP code objects, not multi-arch fatbins). This eliminates JIT compilation, reduces binary/load overhead, and avoids fallback paths or missing `TensileLibrary.dat` / ELF validation failures on cold start.
- **Persistent caches (for library-backed engines):** If an engine calls MIOpen/rocBLAS/Triton, pre-warm and bake persistent kernel/tuning caches into the appliance image (`MIOPEN_FIND_MODE=2`, pre-populated `HIP_CACHE_DIR` / Triton cache).
- **Private pinned runtime:** Bundle a pinned, engine-matched userspace ROCm/TheRock runtime alongside the engine rather than relying on rolling system-wide ROCm upgrades. This isolates ABI/ROCr churn and allows independent compiler vs. runtime selection (e.g., 7.2.4-compiled engine on 10.1 runtime).

---

## 2. AMDGPU / KFD Driver & Unified Memory Optimizations

### IOMMU (`amd_iommu=off` vs. `iommu=pt` vs. On)
- **Biggest driver-level speed lever:** Controlled cross-engine benchmarks on Strix Halo show `amd_iommu=off` delivers **+3% to +9% prefill** and **+1% to +4% decode** across all engines (with some dense-prefill community reports even higher vs. strict translation), and unlocks low-latency USB4 RDMA (~65 µs → 28 µs).
- **`iommu=pt` (passthrough):** Retains basic virtualization/safety but still trails `amd_iommu=off` on deep prompt processing (~10% slower in some `pp2048` runs on specific kernels).
- **Caveats:** `amd_iommu=off` disables the XDNA NPU, strips DMA isolation on external USB4/Thunderbolt ports, and can break S0ix/suspend. For a dedicated, headless, single-engine GPU inference appliance, it should be an **explicit, opt-in boot profile** (defaulting to safe or clearly documented).

### CWSR & Queue-Save Sizing
- **Kernel floor ≥6.18.4 (recommended ≥7.2):** Earlier kernels failed to export `cwsr_size` and `ctl_stack_size` in `/sys/class/kfd/kfd/topology/nodes/*/properties`, causing ROCr to miscalculate VGPR/stack sizes and trigger `HSA_STATUS_ERROR_EXCEPTION` or ring hangs under long prefill.
- **Kernel version vs. speed:** Isolated adjacent-kernel tests (e.g., Linux 7.2 → 7.3 on Strix Halo) show flat inference performance (~0.02% delta). Newer kernels (7.2–7.4) matter for driver fixes, CWSR/MES stability, and USB4/transport support—not raw tokens/s.
- **Recovery:** Keep `amdgpu.gpu_recovery=1` enabled so MES/KFD ring timeouts recover cleanly without requiring a hard reboot.

### SDMA vs. Compute Copy & Zero-Copy vs. Staged Upload
- **Zero-copy is not universally faster or safer:** On Strix Halo's unified LPDDR5X pool, synthetic mapped-memory HIP uploads have been observed to time out under sustained load (e.g., failing at 83/2000 iterations), whereas **bounded owned-RAM staging passed 2000/2000 twice**.
- **Loading without double residency:** Avoid holding both a full CPU copy and a GPU copy simultaneously; stream shards through a bounded pinned staging window (e.g., tens of MiB) directly into GTT-backed allocations.
- **SDMA (`HSA_ENABLE_SDMA`):** Hardware SDMA engines handle async copies, but if ring timeouts or synchronization stalls appear under heavy prefill/mixed transfers, `HSA_ENABLE_SDMA=0` falls back to compute-shader blit kernels as a stability lever.
- **GTT / TTM & UMA carve-out:** Set BIOS fixed UMA carve-out to **512 MiB** (minimum supported on most boards) and let Linux/TTM manage the rest dynamically via `amdgpu.gttsize` + `ttm.pages_limit` (capped at `totalram_pages()` in upstream Linux 7.3+). Raising GTT above physical `MemAvailable` creates zero extra RAM and risks OOM; Mesa/RADV versions do not affect the HIP hot path.

---

## 3. Power, Thermal & Firmware Levers

### Measured Speed Impact
- **TDP scaling (85 W → 120 W+):** Yields **~5%–10% higher throughput** on sustained Strix Halo workloads (e.g., prefill/multi-stream), though decode remains primarily memory-bandwidth bound (~215–256 GB/s LPDDR5X-8000).
- **Power profile & cooling:** Switching to a performance platform profile yielded **+10.4% prefill** on Framework Desktop; aggressive fan curves yielded **+3.7%–4.0% four-stream throughput at the exact same 85 W TDP** on Bosgame M5 by preventing thermal clock pullback.

### What the OS Can Safely Control vs. Board/BIOS-Locked
| Lever | OS-Controllable? | Mechanism & Caveats |
|---|---|---|
| **Platform power profile** | **Yes (safe)** | `power-profiles-daemon` / `/sys/firmware/acpi/platform_profile` (`performance`). Portable across ACPI-compliant boards. |
| **GPU DPM level** | **Yes (safe)** | `/sys/class/drm/card0/device/power_dpm_force_performance_level` (`auto`, `high`, or `profile_peak`). Reduces clock ramp latency on short bursts. |
| **STAPM / PPT Fast / Slow** | **Partial (board-capped)** | `ryzenadj` via `ryzen_smu` (or `/dev/mem`). Hard-capped by OEM BIOS/PMFW ceilings; under heavy compute, SMU can transiently overshoot or throttle at 95–100 °C `tctl`/`apu-skin-temp` regardless of `ryzenadj` settings. |
| **Fan curves / EC registers** | **No (board-specific)** | Raw EC register writes (e.g., AXB35-02 fan boost) are **not portable** across OEM boards and risk thermal runaway or bricking if applied blindly. Must be gated by DMI/board-ID allowlist or left to BIOS. |
| **SMU / PMFW version** | **No (BIOS-locked)** | PMFW is **not** updated by ROCm or `linux-firmware-amdgpu`; it ships only inside OEM BIOS capsules. PMFW `< 10.100.8.0` (e.g., `100.5.0`) has a known GPU+NPU fabric-sync hang (ROCm/TheRock #8709). Do not budget concurrent GPU+NPU workloads on unpatched PMFW; never flash cross-vendor BIOSes. |

---

## 4. Ranked Recommendations for `strix-os`

1. **Engine + Pre-compiled `gfx1151` Code Objects (Highest impact):** Pair a fast HIP engine (e.g., Crucible / StrixFold) compiled AOT for `--offload-arch=gfx1151` with ROCm 7.2.4 (or benchmarked 10.1/10.2) in a pinned private runtime. Avoid system-wide rolling ROCm churn.
2. **Opt-in `amd_iommu=off` Boot Profile (+3–9% prefill, +1–4% decode):** Expose as a clean appliance boot toggle ("Dedicated GPU Inference Mode" vs. "Standard / NPU + DMA-Safe Mode") with clear trade-offs.
3. **Portable Power/DPM Tuning (+5–10% under sustained load):** Default to ACPI `performance` profile and configurable GPU DPM (`high`/`auto`) + optional bounded `ryzenadj` profiles. Gate any EC fan control strictly behind verified DMI board allowlists.
4. **Stable Kernel ≥6.18.4 (7.2–7.4 LTS/stable) + 512 MiB UMA:** Guarantees CWSR/KFD topology properties, `amdgpu.gpu_recovery=1`, and dynamic GTT up to `MemTotal` without chasing bleeding-edge kernel churn.
5. **Bounded Staged Weight Loading:** Prefer bounded pinned staging over raw zero-copy mapped uploads to avoid HIP upload timeouts and double-resident OOM peaks.
