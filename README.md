# `strix-os`

Ultra-lean, immutable Linux base for pure local LLM inference on **AMD Strix Halo (`gfx1151`)** — built for maximum tok/s, low tail latency, native 2-rail USB4 RDMA, zero rolling-update churn, and 1-command atomic A/B rollback.

Instead of a bloated all-in-one distro or rigid engine manager, `strix-os` gives you a **204 MiB read-only EROFS OS core** (`11–15 s` cold boot, `14.6 W` idle, `512 MiB` UMA / `124 GiB` GTT per node) plus clean `systemd-sysext` recipes and bare-metal receipts so you (or your coding agent) can tailor any inference engine on top in minutes.

## Headline Bare-Metal Results (Dual 128 GiB Strix Halo, 2-Rail USB4 RDMA)

| Workload | `strix-os` (2× Strix Halo) | Reference / Notes |
|---|---|---|
| **1-Chat Code (StrixFold, drafts on)** | **`85.53 tok/s`** median (`85.81` peak) | `+10.9%` over Dec 2026 headline (`77.1 tok/s`) |
| **64K Cold Prompt Reading** | **`1,627.5–1,861.6 tok/s`** | `+6.8%` to `+22.1%` over Dec 2026 headline (`1,524 tok/s`) |
| **8 Chats Concurrent (drafts on)** | **`139.25 tok/s`** (`150.94` peak) | `+33.9%` over Dec 2026 headline (`104 tok/s`) |
| **Real Multi-Turn Agentic Coding (3D Web App)** | **`73.25 tok/s`** effective | `Mia-AiLab` 1214 DERISKED 2.9bpw, `0` KFD evictions |
| **Native USB4 RDMA (single rail, 64 B / 1 MiB)** | **`7.8 µs` one-way / `34.35 Gb/s`** | `neuhaus/donnerkeule` `thunderbolt_ibverbs` on Linux 7.3.10 |
| **100 GiB Model Cold Load (`O_DIRECT`)** | **`16.35 s`** (`67.73 GB` `.strixpack`) | Zero page-cache pollution (`strix-pack` + `strix-load-bench`) |
| **Idle Footprint & Power** | **`204 MiB` EROFS, `14.6 W` idle** | `512 MiB` UMA (no BIOS flash), `124 GiB` GTT, `0` KFD evictions |

See the full story, tuning receipts, and busted myths in **[docs/RELEASE-WRITEUP.md](docs/RELEASE-WRITEUP.md)**.

## Architecture

- **Kernel (`kernel/`):** Minimal pinned Linux `7.3.10` (`15 MiB` `vmlinuz`) with in-tree `amdgpu`/KFD, `io_uring`, `EROFS`, `cgroup v2`, `amd_pstate`, and `CONFIG_INFINIBAND` + `neuhaus/donnerkeule` **`thunderbolt_ibverbs`** USB4 RDMA module baked in.
- **Immutable A/B Rootfs (`rootfs/`):** Read-only EROFS A/B root slots (`ROOT_A` / `ROOT_B`, 163 minimal packages, zero desktop/audio/Bluetooth/gaming bloat), `systemd-boot` profiles (`strix-max` default with `amd_iommu=off`, `strix-safe` IOMMU-on fallback), `vm.swappiness=0`, `/tmp` `tmpfs` capped at `4 GiB`, and `cgroup v2` KFD guardrails (`strix-system.slice`).
- **Engine `sysext`s (`sysext/`):** Self-contained, zero-daemon read-only EROFS `systemd-sysext` recipes (`crucible-gfx1151`, `strixfold-gfx1151`) with audited patches and private ROCm runtimes—swap engines in seconds without touching the host OS.
- **Tools (`tools/`):**
  - `tools/strix-ctl/` — OS-only CLI (`status`, `doctor`, `link`, `rollback`).
  - `tools/strix-pack/` — Contiguous 2 MiB-aligned `.strixpack` weight packer + `O_DIRECT`/`io_uring` C benchmark (`strix-load-bench`).

## Quick Verification

```bash
make check
```

Runs public-release hygiene checks, `shellcheck`, kernel/RDMA/rootfs/`sysext` dry-run validations, and all unit tests (`strix-ctl` + `strix-pack`).

## Documentation & Benchmarks

- [Public Release Write-Up & Tuning Playbook](docs/RELEASE-WRITEUP.md)
- [Max-Speed Blueprint](docs/max-speed-blueprint.md)
- [StrixFold Dec 2026 Head-to-Head (`85.53 / 1,627.5 / 139.25`)](docs/benchmarks/strixfold-v3-vs-dec2026.md)
- [256K Multi-Turn Full-System Bottleneck Profile](docs/benchmarks/strixfold-256k-profile.md)
- [Mia-AiLab DERISKED 2.9bpw + Replicated DSpark A/B](docs/benchmarks/mia-derisked-v3.md)
- [Reboot-Free Bare-Metal A/B Sweep](docs/benchmarks/v3-ab-sweep.md)
