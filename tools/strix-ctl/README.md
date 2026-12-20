# `strix-ctl`

Stdlib-only Python 3.10+ appliance control and diagnostics CLI for `strix-os`.

## Usage

```bash
# Live appliance status (VRAM/GTT headroom, boot profile, KFD health, sensors, USB4, A/B slot)
./tools/strix-ctl/strix-ctl status [--json]

# Guardrail & configuration checks (exits 0 if all pass, non-zero otherwise)
./tools/strix-ctl/strix-ctl doctor [--json]

# Inspect or switch dual-node USB4 data-plane mode (usb4-ip vs usb4-rdma)
./tools/strix-ctl/strix-ctl link status [--json]
./tools/strix-ctl/strix-ctl link usb4-ip [--dry-run] [--json]
./tools/strix-ctl/strix-ctl link usb4-rdma [--dry-run] [--json]

# Atomically flip the A/B boot slot in loader.conf and state file
./tools/strix-ctl/strix-ctl rollback [--dry-run] [--no-reboot] [--json]
```

## Guardrails

- `doctor` checks BIOS UMA carveout (`<= 512 MiB`), kernel boot flags (`amd_iommu=off`, `amd_pstate=active`, `transparent_hugepage=always`, `ttm.pages_limit`), `vm.swappiness=0`, cgroup v2 `strix-system.slice/memory.max`, and USB4 link state.
- `link usb4-rdma` refuses cleanly if `amd_iommu=off` (`strix-max`) is not active.
- `rollback` verifies the target slot entry exists in `loader/entries/` before atomically updating `loader.conf` and `active-slot`.

## Injectable Paths & Testing

All system paths can be overridden via environment variables for offline or rootless testing:

- `STRIX_SYSFS_ROOT` (default `/sys`)
- `STRIX_PROC_ROOT` (default `/proc`)
- `STRIX_BOOT_ROOT` (default `/boot`)
- `STRIX_STATE_DIR` (default `/var/lib/strix`)

Run the unit test suite:

```bash
python3 -m unittest discover -s tools/strix-ctl/tests -v
```
