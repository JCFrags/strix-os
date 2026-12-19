# `strix-os` — Landscape, Prior Art & Architecture Options

Initial research and design framing for an ultra-lean, public-release-ready Linux inference appliance targeting **AMD Strix Halo** (single and dual-node) and **Duo**.

---

## 1. Prior Art & Key Lessons

### `satisfanly/OKO` (Apache-2.0)
- **What it is:** A headless Yocto/Poky 6.0 appliance built specifically for the GMKtec EVO-X2 (128 GB). Ships Mesa RADV/Vulkan and a custom Vulkan `llama.cpp` fork, with no desktop/audio/Bluetooth.
- **Gaps & caveats:**
  - **No ROCm/HIP stack:** Vulkan-only; no support for HIP-native engines (Crucible, StrixFold, Gufo, vLLM).
  - **Board-locked & stale:** Hard-coded EVO-X2 EC/power/fan controls and a 96 GiB fixed UMA carveout assumption (suboptimal vs. 512 MiB fixed + dynamic GTT). Public repo has not advanced since v0.2.1.
  - **Memory reality check:** OKO's "~0.5 GB idle" claim is not a matched measurement. On a 128 GiB Strix Halo host, ~2.0 GiB is irreducible Linux `struct page` metadata and ~0.8 GiB is zone safety reserve. Yocto does **not** magically recover gigabytes of RAM over a lean standard Linux userspace (~150–250 MiB PSS).
- **What to borrow:** Headless-by-default footprint, on-demand services, explicit memory reserve awareness, and a clean appliance UX.

### `LucRoot/Strix-Halo-Linux-Memory-Survival-Kit` (PolyForm Noncommercial — *concept reference only, do not copy code*)
- **Core problem:** On unified-memory APUs, memory pressure and swapping trigger a destructive **AMD KFD restore-worker thrash loop** (tearing down and endlessly restoring GPU mappings), turning routine model loads into hour-long hangs.
- **What to adopt (clean-room):**
  - **cgroup v2 memory budgets** enforcing hard ceilings on inference workloads so the host, SSH, and KFD always retain safe headroom.
  - Sane swap/zram policy (never counting swap as GPU-active capacity) and built-in memory/KFD triage diagnostics.

### `hyukudan/strix-halo-usb4-driver` (GPL-2.0) + Dual-Node Lab Findings
- **What it is:** Out-of-tree Linux 7.3+ kernel patch series (49 stable patches) adding `USB4STREAM` character devices for direct host-memory DMA over dual USB4 cables.
- **Measured on dual 128 GB Strix Halo hardware:** Reached **~41–42 Gb/s** aggregate across 4 streams (2 cables) vs. ~19 Gb/s dual TCP, cutting 22.8K FP16 KV handoff wire time from ~250 ms to ~119 ms.
- **Critical caveat:** Enabling `USB4STREAM` blacklists `thunderbolt_net` (displacing IP-over-USB4). It is a huge win for heavy KV/tensor-parallel transfers, but users who want standard USB4 IP/MPTCP networking need the stock path.
- **Design implication:** Ship a pinned kernel with `thunderbolt_stream` built in, exposed as a **clean boot/runtime profile toggle** (`usb4-ip` vs. `usb4-stream`) with deterministic udev/systemd link bring-up.

---

## 2. Base Distro & Build System Options

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A. Immutable OCI / `bootc` image** (Fedora or Debian base + pinned custom kernel + A/B atomic updates) | Standard package ecosystem; trivial to ship ROCm/HIP & Podman; atomic A/B updates & instant rollback; one `Containerfile` builds multiple hardware targets (Strix Halo + Duo); easy for community to audit/fork; same lean RAM footprint (~150–250 MiB userspace) | Slightly larger *disk* image than Yocto (~1.5–2.5 GB vs. ~500 MB), irrelevant on NVMe | **Recommended** |
| **B. Yocto / Poky** (OKO's approach) | Tightest disk footprint; full source-level control | High maintenance burden for ROCm/HIP/Python/Rust stacks (reason OKO stayed Vulkan-only); slow builds; brittle per-board BSPs; high barrier for community PRs | **Not recommended** |
| **C. Buildroot** | Ultra-tiny, fast builds | Embedded-focused; painful to maintain glibc + ROCm/HIP + container runtimes | **Not recommended** |
| **D. NixOS** (Hellas approach) | Declarative, atomic rollbacks, reproducible | Steep learning curve for public users; non-standard FHS breaks prebuilt ROCm/engine binaries without wrapping | **Runner-up** |

---

## 3. What Makes `strix-os` Genuinely Better Than OKO

1. **ROCm/HIP first-class + isolated engine runtimes:** Host stays ultra-lean and pinned; inference engines (Crucible, StrixFold, Gufo, llama.cpp, vLLM) run with pinned per-engine runtimes (e.g., ROCm 7.2.4 or 10.x) so one engine's SDK never breaks another.
2. **KFD-safe memory architecture by default:** Optimal dynamic GTT/TTM tuning (512 MiB fixed UMA guidance), cgroup v2 memory guardrails against KFD thrash, and built-in peak-memory accounting.
3. **Native 40 Gbps USB4 dual-node support:** Pinned kernel carrying the `USB4STREAM` patches + KFD fixes, with a clean profile switch between standard USB4 IP/MPTCP and 40 Gbps `USB4STREAM` DMA.
4. **True non-rolling, atomic A/B updates:** Versioned, tested releases with one-command rollback (`bootc rollback`), eliminating rolling-update churn.
5. **Multi-hardware & safe defaults:** Modular hardware profiles (Strix Halo generic + board-safe tunables, plus **Duo**), IOMMU enabled by default (with documented opt-in toggle for the +3–9% perf trade-off), and no hard-coded vendor EC/BIOS hacks.

---

## 4. Open Questions Before Architecture Lock

1. **Duo target specs:** Exact SoC/GPU/RAM/storage/interconnect details for Duo (e.g., x86 vs. ARM64, ROCm vs. CUDA/Vulkan, single vs. multi-node).
2. **Base family preference:** Fedora `bootc` (newer kernels/ROCm/SELinux-ready, native `bootc` tooling) vs. Debian-based `bootc` / `systemd-sysupdate` (familiar, ultra-minimal).
3. **Engine packaging model:** Bare-metal appliance with optional Podman containers for engines (recommended for isolation), or pre-baked single-engine image?
4. **Update & distribution channel:** GitHub Container Registry (`ghcr.io`) for atomic `bootc` updates + GitHub Releases for installer ISOs?
