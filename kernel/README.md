# `strix-os` Kernel

Minimal, pinned Linux 7.3/7.4 kernel configuration and reproducible build scripts for AMD Strix Halo (`gfx1151`).

## Layout

- `configs/strix-halo.fragment` — Kconfig fragment applied over `x86_64` `defconfig`.
  - **Enabled:** in-tree `amdgpu` (`CONFIG_DRM_AMDGPU=m`), `CONFIG_HSA_AMD=y`, `CONFIG_DRM_AMDGPU_USERPTR=y`, `CONFIG_AMD_PMC=y`, `CONFIG_X86_AMD_PSTATE=y`, `CONFIG_USB4=y`, `CONFIG_USB4_NET=m` (`thunderbolt_net`), `CONFIG_IO_URING=y`, `CONFIG_EROFS_FS=y`, `CONFIG_EROFS_FS_ZIP=y`, `CONFIG_CGROUPS=y`, `CONFIG_MEMCG=y`, `CONFIG_TRANSPARENT_HUGEPAGE=y`, `CONFIG_TRANSPARENT_HUGEPAGE_ALWAYS=y`, `CONFIG_MPTCP=y`, `CONFIG_NVME_CORE=y`, `CONFIG_BLK_DEV_NVME=y`, `CONFIG_EFI_STUB=y`.
  - **Stripped:** audio (`SOUND`/`SND`), Bluetooth (`BT`), Wi-Fi (`WLAN`/`WIRELESS`), non-AMD GPUs (`NOUVEAU`, `I915`, `XE`, `RADEON`), gaming/media/legacy inputs (`INPUT_JOYSTICK`, `MEDIA_SUPPORT`, `PARPORT`), Soft-RoCE (`INFINIBAND_RXE`), `ZRAM`, and `PRINTK_INDEX`.
- `build-kernel.sh` — Reproducible kernel build script. Stages `boot/vmlinuz-<krel>`, `lib/modules/<krel>/`, and `usr/src/linux-headers-<krel>/`.
- `rdma/build-strix-rdma.sh` — Out-of-tree build recipe for opt-in native USB4 RDMA (`strix-rdma` / `donnerkeule`, GPL-2.0).

## Building the Kernel

Verify configuration and build plan without downloading:

```bash
./kernel/build-kernel.sh --dry-run
```

Run a full build (pinning version and optional checksum via environment variables):

```bash
KERNEL_VERSION=7.3.0 KERNEL_SHA256=<sha256> ./kernel/build-kernel.sh
```

Key environment variables:
- `KERNEL_VERSION` (default: `7.3.0`) — Pinned Linux 7.3/7.4 release.
- `KERNEL_SERIES` (default: `v7.x`) — kernel.org release series.
- `KERNEL_SHA256` — Optional SHA-256 checksum for tarball verification.
- `STAGING_DIR` (default: `kernel/staging`) — Output directory for `vmlinuz`, modules, and headers.
- `JOBS` (default: `$(nproc)`) — Parallel build concurrency.

## Opt-In USB4 RDMA Module

Native USB4 RDMA (`strix-rdma` / `donnerkeule`, GPL-2.0) is built out-of-tree against the staged kernel headers and installed to `/lib/modules/<kver>/extra/`. It is blacklisted from auto-loading at boot so `thunderbolt_net` remains the default; activate it on the `strix-max` (`amd_iommu=off`) profile with `strix-ctl link usb4-rdma`.

Verify build plan:

```bash
./kernel/rdma/build-strix-rdma.sh --dry-run
```

Build against staged headers:

```bash
RDMA_REPO_URL=<repo-url> RDMA_REF=<tag-or-sha> ./kernel/rdma/build-strix-rdma.sh
```
