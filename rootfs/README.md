# `strix-os` Rootfs & Immutable A/B Layout

This directory contains the read-only appliance rootfs overlay, `systemd-boot`
profiles, USB4/networking/system tuning configs, and the reproducible EROFS
image builder (`build-rootfs.sh`).

## A/B Partition Layout

| Partition Label | Filesystem | Size | Purpose |
|---|---|---|---|
| `EFI` | FAT32 | 1 GiB | `systemd-boot` loader, kernel (`vmlinuz-strix`), initramfs, and boot entries |
| `ROOT_A` | EROFS (read-only) | 4 GiB | Primary immutable OS root slot |
| `ROOT_B` | EROFS (read-only) | 4 GiB | Secondary immutable OS root slot for atomic A/B updates & rollback |
| `VAR_DATA` | XFS / ext4 | Remaining NVMe | Persistent `/var/lib/strix` (model weight packs, KV cache store, `sysext` images) |

## Boot Profiles (`systemd-boot`)

- **`strix-max` (default):** Pure-GPU max-speed profile (`amd_iommu=off`,
  `amd_pstate=active`, `processor.max_cstate=1`, `transparent_hugepage=always`,
  `amdgpu.gpu_recovery=1`, `ttm.pages_limit` & `ttm.page_pool_size` set to
  `MemTotal - 8 GiB`).
- **`strix-safe` (fallback):** IOMMU-on fallback profile for NPU / USB4-IP DMA
  isolation; drops `amd_iommu=off` while keeping `amd_pstate=active`,
  `transparent_hugepage=always`, `amdgpu.gpu_recovery=1`, and `ttm` limits.

Default `ttm.pages_limit=31457280` corresponds to 120 GiB of 4 KiB pages on a
128 GiB host with 8 GiB OS headroom.

## System & USB4 Tuning Included

- **Management & Data-Plane Networking:** `eno1` DHCP management
  (`10-mgmt-eno1.network`) + dual-cable `thunderbolt-net` links with MTU 9000,
  IPv4 link-local, and MPTCP (`20-usb4-ip.network`, `70-strix-usb4.rules`).
- **Kernel Sysctls (`90-strix-os.conf`):** `vm.swappiness=0`,
  `net.mptcp.enabled=1`, and 40 Gbps TCP/socket buffer tuning.
- **KFD Thrash Guardrail (`strix-system.slice`):** cgroup v2 slice capped at
  `MemoryHigh=3G` / `MemoryMax=4G` for background services and SSH.
- **IRQ & Power Services:** `strix-usb4-irq.service` (USB4/NHI IRQ affinity +
  runtime PM wake) and `strix-power.service` (`platform_profile=performance`,
  AMDGPU `power_dpm_force_performance_level=high`).

## Building & Validating

```bash
# Validate required files and TTM calculation only
./rootfs/build-rootfs.sh --check

# Validate, stage overlay, and preview mkfs.erofs command (no root or erofs-utils needed)
./rootfs/build-rootfs.sh --dry-run

# Build reproducible EROFS image (requires erofs-utils / mkfs.erofs)
./rootfs/build-rootfs.sh --mem-gib 128 --headroom-gib 8 --output rootfs/out/strix-os-rootfs.erofs
```
