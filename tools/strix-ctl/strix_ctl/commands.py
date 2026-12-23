"""Subcommand implementations for strix-ctl."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .paths import CommandRunner, SystemPaths, atomic_write_text, default_command_runner
from .sysinfo import (
    MIB,
    detect_boot_profile,
    is_iommu_off,
    parse_loader_default,
    read_active_slot,
    read_cgroup_system_slice_memory_max,
    read_cmdline,
    read_gpu_memory,
    read_gpu_sensors,
    read_kfd_health,
    read_loaded_modules,
    read_swappiness,
    read_text_if_exists,
    read_usb4_interfaces,
    read_usb4_link_mode,
)


MAX_UMA_MIB = 512
MIN_USB4_MTU = 9000


def _bytes_to_mib(value: int | None) -> float | None:
    if value is None:
        return None
    return round(value / MIB, 1)


def cmd_status(paths: SystemPaths) -> tuple[int, dict[str, Any]]:
    """Collect live appliance status."""
    cmdline = read_cmdline(paths)
    profile = detect_boot_profile(cmdline)
    gpu_mem = read_gpu_memory(paths)
    kfd = read_kfd_health(paths)
    sensors = read_gpu_sensors(paths)
    link_mode = read_usb4_link_mode(paths)
    usb4_ifaces = read_usb4_interfaces(paths)
    active_slot = read_active_slot(paths)

    data: dict[str, Any] = {
        "boot_profile": profile,
        "iommu_off": is_iommu_off(cmdline),
        "active_slot": active_slot,
        "memory": {
            "card": gpu_mem["card"],
            "vram_total_mib": _bytes_to_mib(gpu_mem["vram_total_bytes"]),
            "vram_used_mib": _bytes_to_mib(gpu_mem["vram_used_bytes"]),
            "vram_free_mib": _bytes_to_mib(gpu_mem["vram_free_bytes"]),
            "gtt_total_mib": _bytes_to_mib(gpu_mem["gtt_total_bytes"]),
            "gtt_used_mib": _bytes_to_mib(gpu_mem["gtt_used_bytes"]),
            "gtt_free_mib": _bytes_to_mib(gpu_mem["gtt_free_bytes"]),
        },
        "kfd": kfd,
        "sensors": sensors,
        "usb4": {
            "mode": link_mode,
            "interfaces": usb4_ifaces,
        },
    }
    return 0, data


def format_status(data: dict[str, Any]) -> str:
    mem = data["memory"]
    kfd = data["kfd"]
    sensors = data["sensors"]
    usb4 = data["usb4"]

    lines = [
        f"Boot profile : {data['boot_profile']} (amd_iommu={'off' if data['iommu_off'] else 'on'})",
        f"Active slot  : {data['active_slot'] or 'unknown'}",
        f"KFD / GPU    : {'healthy' if kfd['healthy'] else 'unhealthy'} "
        f"(card={mem['card'] or 'none'}, kfd_nodes={kfd['kfd_gpu_nodes']})",
        f"VRAM         : free={mem['vram_free_mib']} MiB / total={mem['vram_total_mib']} MiB",
        f"GTT          : free={mem['gtt_free_mib']} MiB / total={mem['gtt_total_mib']} MiB",
        f"Sensors      : temp={sensors['temp_c']} C, power={sensors['power_w']} W",
        f"USB4 mode    : {usb4['mode']}",
    ]
    if usb4["interfaces"]:
        for iface in usb4["interfaces"]:
            lines.append(
                f"  - {iface['name']}: state={iface['operstate']} "
                f"mtu={iface['mtu']} speed={iface['speed_mbps']} Mb/s"
            )
    else:
        lines.append("  - (no USB4 network interfaces detected)")
    return "\n".join(lines)


def cmd_doctor(paths: SystemPaths) -> tuple[int, dict[str, Any]]:
    """Run health and configuration guardrail checks."""
    cmdline = read_cmdline(paths)
    gpu_mem = read_gpu_memory(paths)
    swappiness = read_swappiness(paths)
    cgroup_mem_max = read_cgroup_system_slice_memory_max(paths)
    link_mode = read_usb4_link_mode(paths)
    usb4_ifaces = read_usb4_interfaces(paths)
    modules = read_loaded_modules(paths)

    checks: list[dict[str, Any]] = []

    def add_check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    # 1. BIOS UMA carveout <= 512 MiB
    vram_total = gpu_mem["vram_total_bytes"]
    if vram_total is None:
        add_check("bios_uma_carveout", False, "VRAM total unavailable in sysfs")
    else:
        vram_mib = round(vram_total / MIB, 1)
        ok = vram_total <= MAX_UMA_MIB * MIB
        detail = (
            f"{vram_mib} MiB (<= {MAX_UMA_MIB} MiB)"
            if ok
            else f"{vram_mib} MiB exceeds {MAX_UMA_MIB} MiB limit; set BIOS UMA to 512 MiB"
        )
        add_check("bios_uma_carveout", ok, detail)

    # 2. Kernel boot flags
    iommu_val = cmdline.get("amd_iommu")
    add_check(
        "kernel_amd_iommu",
        iommu_val == "off",
        f"amd_iommu={iommu_val}" if iommu_val is not None else "amd_iommu not set (expected amd_iommu=off for strix-max)",
    )

    pstate_val = cmdline.get("amd_pstate")
    add_check(
        "kernel_amd_pstate",
        pstate_val == "active",
        f"amd_pstate={pstate_val}" if pstate_val is not None else "amd_pstate not set (expected active)",
    )

    thp_val = cmdline.get("transparent_hugepage")
    add_check(
        "kernel_transparent_hugepage",
        thp_val == "madvise",
        f"transparent_hugepage={thp_val}" if thp_val is not None else "transparent_hugepage not set (expected madvise)",
    )

    ttm_raw = cmdline.get("ttm.pages_limit")
    ttm_ok = isinstance(ttm_raw, str) and ttm_raw.isdigit() and int(ttm_raw) > 0
    add_check(
        "kernel_ttm_pages_limit",
        ttm_ok,
        f"ttm.pages_limit={ttm_raw}" if ttm_raw is not None else "ttm.pages_limit not set",
    )

    # 3. vm.swappiness == 0
    add_check(
        "vm_swappiness",
        swappiness == 0,
        f"vm.swappiness={swappiness}" if swappiness is not None else "vm.swappiness unreadable",
    )

    # 4. cgroup v2 strix-system.slice memory.max
    if cgroup_mem_max is None:
        add_check("cgroup_system_slice_memory_max", False, "strix-system.slice/memory.max not found")
    elif cgroup_mem_max == "max":
        add_check("cgroup_system_slice_memory_max", False, "memory.max is unbounded ('max')")
    elif cgroup_mem_max.isdigit() and int(cgroup_mem_max) > 0:
        add_check("cgroup_system_slice_memory_max", True, f"memory.max={cgroup_mem_max} bytes")
    else:
        add_check("cgroup_system_slice_memory_max", False, f"unexpected memory.max={cgroup_mem_max!r}")

    # 5. USB4 link state
    if link_mode == "usb4-rdma":
        rdma_loaded = (
            "thunderbolt_ibverbs" in modules
            or "strix_rdma" in modules
            or "donnerkeule" in modules
        )
        ok = rdma_loaded and is_iommu_off(cmdline)
        detail = (
            "usb4-rdma active (thunderbolt_ibverbs loaded, amd_iommu=off)"
            if ok
            else "usb4-rdma requires thunderbolt_ibverbs module loaded and amd_iommu=off"
        )
        add_check("usb4_link_state", ok, detail)
    else:
        up_ifaces = [
            i for i in usb4_ifaces
            if i["operstate"] == "up" and (i["mtu"] or 0) >= MIN_USB4_MTU
        ]
        if up_ifaces:
            names = ", ".join(f"{i['name']}(mtu={i['mtu']})" for i in up_ifaces)
            add_check("usb4_link_state", True, f"usb4-ip up: {names}")
        elif usb4_ifaces:
            summary = ", ".join(f"{i['name']}(state={i['operstate']},mtu={i['mtu']})" for i in usb4_ifaces)
            add_check("usb4_link_state", False, f"usb4-ip interfaces not ready (need up + mtu>={MIN_USB4_MTU}): {summary}")
        else:
            add_check("usb4_link_state", False, "no USB4 network interfaces found")

    all_ok = all(c["ok"] for c in checks)
    data = {
        "ok": all_ok,
        "passed": sum(1 for c in checks if c["ok"]),
        "failed": sum(1 for c in checks if not c["ok"]),
        "checks": checks,
    }
    return (0 if all_ok else 1), data


def format_doctor(data: dict[str, Any]) -> str:
    lines = []
    for check in data["checks"]:
        tag = "PASS" if check["ok"] else "FAIL"
        lines.append(f"[{tag}] {check['name']}: {check['detail']}")
    summary = "ALL CHECKS PASSED" if data["ok"] else f"{data['failed']} CHECK(S) FAILED"
    lines.append(f"\nSummary: {summary} ({data['passed']}/{len(data['checks'])})")
    return "\n".join(lines)


def cmd_link(
    paths: SystemPaths,
    action: str,
    *,
    dry_run: bool = False,
    runner: CommandRunner = default_command_runner,
) -> tuple[int, dict[str, Any]]:
    """Report or switch dual-node USB4 data-plane mode."""
    cmdline = read_cmdline(paths)
    iommu_off = is_iommu_off(cmdline)
    profile = detect_boot_profile(cmdline)
    current_mode = read_usb4_link_mode(paths)
    modules = read_loaded_modules(paths)
    usb4_ifaces = read_usb4_interfaces(paths)

    if action == "status":
        return 0, {
            "action": "status",
            "mode": current_mode,
            "boot_profile": profile,
            "iommu_off": iommu_off,
            "modules": {
                "thunderbolt_net": "thunderbolt_net" in modules,
                "thunderbolt_ibverbs": (
                    "thunderbolt_ibverbs" in modules
                    or "strix_rdma" in modules
                    or "donnerkeule" in modules
                ),
            },
            "interfaces": usb4_ifaces,
        }

    if action == "usb4-rdma" and not iommu_off:
        return 1, {
            "action": action,
            "ok": False,
            "mode": current_mode,
            "boot_profile": profile,
            "iommu_off": False,
            "error": "usb4-rdma requires amd_iommu=off (strix-max boot profile); refusing to switch while IOMMU is enabled",
        }

    if action == "usb4-ip":
        commands = [
            ["modprobe", "-r", "thunderbolt_ibverbs"],
            ["modprobe", "thunderbolt_net"],
        ]
    elif action == "usb4-rdma":
        commands = [
            ["modprobe", "-r", "thunderbolt_net"],
            ["modprobe", "thunderbolt_ibverbs"],
        ]
    else:
        return 1, {"action": action, "ok": False, "error": f"unsupported link action: {action}"}

    executed: list[dict[str, Any]] = []
    if not dry_run:
        for cmd in commands:
            res = runner(cmd)
            executed.append({
                "cmd": cmd,
                "returncode": res.returncode,
                "stdout": res.stdout.strip(),
                "stderr": res.stderr.strip(),
            })
            # Unloading a module that isn't loaded can return non-zero; only fail on load step.
            if res.returncode != 0 and "-r" not in cmd:
                return 1, {
                    "action": action,
                    "ok": False,
                    "dry_run": False,
                    "previous_mode": current_mode,
                    "mode": current_mode,
                    "commands": commands,
                    "executed": executed,
                    "error": f"command failed: {' '.join(cmd)}: {res.stderr.strip()}",
                }
        atomic_write_text(paths.link_mode_file, f"{action}\n")

    return 0, {
        "action": action,
        "ok": True,
        "dry_run": dry_run,
        "previous_mode": current_mode,
        "mode": action,
        "commands": commands,
        "executed": executed,
    }


def format_link(data: dict[str, Any]) -> str:
    if data.get("action") == "status":
        lines = [
            f"USB4 link mode : {data['mode']}",
            f"Boot profile   : {data['boot_profile']} (amd_iommu={'off' if data['iommu_off'] else 'on'})",
            f"Modules        : thunderbolt_net={data['modules']['thunderbolt_net']}, strix_rdma={data['modules']['strix_rdma']}",
        ]
        for iface in data["interfaces"]:
            lines.append(f"  - {iface['name']}: state={iface['operstate']} mtu={iface['mtu']}")
        return "\n".join(lines)

    if not data.get("ok", True):
        return f"ERROR: {data.get('error', 'link switch failed')}"

    prefix = "[dry-run] " if data.get("dry_run") else ""
    lines = [f"{prefix}Switched USB4 link mode: {data['previous_mode']} -> {data['mode']}"]
    for cmd in data.get("commands", []):
        lines.append(f"  $ {' '.join(cmd)}")
    return "\n".join(lines)


def _resolve_target_entry(paths: SystemPaths, current_default: str | None, target_slot: str) -> str | None:
    """Resolve and verify the systemd-boot loader entry for target_slot ('A' or 'B')."""
    entries_dir = paths.loader_entries_dir
    if not entries_dir.is_dir():
        return None

    target_lower = target_slot.lower()
    other_lower = "b" if target_lower == "a" else "a"

    candidates: list[str] = []
    if current_default:
        stem = current_default[:-5] if current_default.endswith(".conf") else current_default
        for sep in ("-", "_"):
            if stem.lower().endswith(f"{sep}{other_lower}"):
                candidates.append(f"{stem[:-2]}{sep}{target_lower}.conf")

    candidates.extend([
        f"strix-slot-{target_lower}.conf",
        f"strix-max-{target_lower}.conf",
        f"strix-{target_lower}.conf",
    ])

    for name in candidates:
        if (entries_dir / name).is_file():
            return name

    # Fallback: scan entries dir for any *.conf ending with -a.conf / -b.conf
    for entry in sorted(entries_dir.iterdir()):
        if entry.is_file() and entry.name.lower().endswith(f"-{target_lower}.conf"):
            return entry.name
    return None


def _update_loader_conf_content(existing: str | None, target_entry: str) -> str:
    if not existing:
        return f"default {target_entry}\n"
    lines = existing.splitlines()
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            parts = stripped.split(None, 1)
            if parts and parts[0] == "default":
                new_lines.append(f"default {target_entry}")
                replaced = True
                continue
        new_lines.append(line)
    if not replaced:
        new_lines.append(f"default {target_entry}")
    return "\n".join(new_lines) + "\n"


def cmd_rollback(
    paths: SystemPaths,
    *,
    dry_run: bool = False,
    no_reboot: bool = False,
    runner: CommandRunner = default_command_runner,
) -> tuple[int, dict[str, Any]]:
    """Atomically flip the A/B boot slot in loader.conf and state file."""
    current_slot = read_active_slot(paths)
    if current_slot not in ("A", "B"):
        return 1, {
            "ok": False,
            "error": "unable to determine current active slot (expected A or B)",
        }

    target_slot = "B" if current_slot == "A" else "A"
    current_default = parse_loader_default(paths)
    target_entry = _resolve_target_entry(paths, current_default, target_slot)

    if target_entry is None:
        return 1, {
            "ok": False,
            "current_slot": current_slot,
            "target_slot": target_slot,
            "error": f"target slot {target_slot} boot entry not found in {paths.loader_entries_dir}",
        }

    reboot_triggered = False
    if not dry_run:
        existing_loader = read_text_if_exists(paths.loader_conf)
        new_loader = _update_loader_conf_content(existing_loader, target_entry)
        atomic_write_text(paths.loader_conf, new_loader)
        atomic_write_text(paths.active_slot_file, f"{target_slot}\n")

        if not no_reboot:
            res = runner(["systemctl", "reboot"])
            if res.returncode != 0:
                return 1, {
                    "ok": False,
                    "current_slot": current_slot,
                    "target_slot": target_slot,
                    "target_entry": target_entry,
                    "error": f"reboot failed: {res.stderr.strip()}",
                }
            reboot_triggered = True

    return 0, {
        "ok": True,
        "dry_run": dry_run,
        "no_reboot": no_reboot,
        "reboot_triggered": reboot_triggered,
        "previous_slot": current_slot,
        "active_slot": target_slot,
        "target_entry": target_entry,
    }


def format_rollback(data: dict[str, Any]) -> str:
    if not data.get("ok"):
        return f"ERROR: {data.get('error', 'rollback failed')}"
    prefix = "[dry-run] " if data.get("dry_run") else ""
    msg = (
        f"{prefix}Flipped A/B boot slot: {data['previous_slot']} -> {data['active_slot']} "
        f"(entry: {data['target_entry']})"
    )
    if data.get("dry_run"):
        return msg + " — no files modified"
    if data.get("reboot_triggered"):
        return msg + " — reboot initiated"
    return msg + " — reboot skipped (--no-reboot)"
