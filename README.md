# `strix-os`

Ultra-lean, immutable Linux appliance for pure local LLM inference on **AMD Strix Halo (`gfx1151`)** — built for maximum tok/s, low tail latency, zero rolling-update churn, and 1-command atomic A/B rollback.

## Architecture Overview

- **Kernel (`kernel/`):** Minimal pinned Linux 7.3/7.4 config with in-tree `amdgpu`/KFD, `thunderbolt_net`, `io_uring`, `EROFS`, `cgroup v2`, and `amd_pstate`, stripped of desktop/audio/Bluetooth/gaming bloat, plus an opt-in native USB4 RDMA (`strix-rdma` / `donnerkeule`) module recipe.
- **Immutable A/B Rootfs (`rootfs/`):** Read-only EROFS A/B root slots (`ROOT_A` / `ROOT_B`), `systemd-boot` profiles (`strix-max` default with `amd_iommu=off`, `strix-safe` IOMMU-on fallback), dual-cable USB4 `udev` carrier-up rules, `systemd-networkd` MTU 9000 + MPTCP config, IRQ/CPU wake and power tuning, `vm.swappiness=0`, and `cgroup v2` KFD guardrails (`strix-system.slice`).
- **Engine `sysext` (`sysext/`):** Self-contained read-only EROFS `systemd-sysext` engine images (Phase 2: `crucible-gfx1151.raw` + `strix-pack`).
- **Appliance CLI (`tools/strix-ctl/`):** `strix-ctl status`, `doctor`, `link` (`usb4-ip` / `usb4-rdma`), and `rollback` (atomic A/B slot switch).

## Quick Verification

```bash
make check
```

Runs public-release hygiene checks, `shellcheck`, kernel & rootfs dry-run validations, and the `strix-ctl` unit test suite.

## Documentation

- [v0.1 Specification](docs/v0.1-spec.md)
- [Max-Speed Blueprint](docs/max-speed-blueprint.md)
