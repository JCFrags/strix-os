"""Read-only probes for procfs, sysfs, DRM/KFD, USB4, cgroup v2, and A/B slots."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .paths import SystemPaths


MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024


def read_text_if_exists(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def read_int_if_exists(path: Path) -> int | None:
    raw = read_text_if_exists(path)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def read_cmdline(paths: SystemPaths) -> dict[str, str | bool]:
    """Parse /proc/cmdline into a dict of kernel parameters."""
    raw = read_text_if_exists(paths.proc_root / "cmdline")
    if not raw:
        return {}
    params: dict[str, str | bool] = {}
    for token in raw.split():
        if "=" in token:
            key, val = token.split("=", 1)
            params[key] = val
        else:
            params[token] = True
    return params


def detect_boot_profile(cmdline: dict[str, str | bool]) -> str:
    """Determine active boot profile: strix-max vs strix-safe."""
    explicit = cmdline.get("strix.profile")
    if isinstance(explicit, str) and explicit in ("strix-max", "strix-safe"):
        return explicit
    if cmdline.get("amd_iommu") == "off":
        return "strix-max"
    return "strix-safe"


def is_iommu_off(cmdline: dict[str, str | bool]) -> bool:
    """Return True if amd_iommu=off is active in kernel cmdline."""
    return cmdline.get("amd_iommu") == "off"


def read_loaded_modules(paths: SystemPaths) -> set[str]:
    """Read loaded kernel module names from /proc/modules."""
    raw = read_text_if_exists(paths.proc_root / "modules")
    if not raw:
        return set()
    modules: set[str] = set()
    for line in raw.splitlines():
        parts = line.split()
        if parts:
            modules.add(parts[0])
    return modules


def read_swappiness(paths: SystemPaths) -> int | None:
    return read_int_if_exists(paths.proc_root / "sys" / "vm" / "swappiness")


def read_meminfo(paths: SystemPaths) -> dict[str, int]:
    """Parse /proc/meminfo values into bytes."""
    raw = read_text_if_exists(paths.proc_root / "meminfo")
    if not raw:
        return {}
    result: dict[str, int] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if not parts:
            continue
        try:
            value = int(parts[0])
        except ValueError:
            continue
        unit = parts[1].lower() if len(parts) > 1 else ""
        if unit == "kb":
            value *= 1024
        result[key] = value
    return result


def find_amdgpu_card(paths: SystemPaths) -> Path | None:
    """Locate the first DRM card directory with amdgpu mem_info or vendor 0x1002."""
    drm_dir = paths.sysfs_root / "class" / "drm"
    if not drm_dir.is_dir():
        return None
    candidates = sorted(
        p for p in drm_dir.iterdir()
        if re.fullmatch(r"card[0-9]+", p.name)
    )
    for card in candidates:
        device = card / "device"
        if (device / "mem_info_vram_total").exists() or (device / "mem_info_gtt_total").exists():
            return card
        vendor = read_text_if_exists(device / "vendor")
        if vendor and vendor.lower() == "0x1002":
            return card
    return candidates[0] if candidates else None


def read_gpu_memory(paths: SystemPaths) -> dict[str, Any]:
    """Read VRAM and GTT totals, used, and headroom in bytes and MiB."""
    card = find_amdgpu_card(paths)
    if card is None:
        return {
            "card": None,
            "vram_total_bytes": None,
            "vram_used_bytes": None,
            "vram_free_bytes": None,
            "gtt_total_bytes": None,
            "gtt_used_bytes": None,
            "gtt_free_bytes": None,
        }
    device = card / "device"
    vram_total = read_int_if_exists(device / "mem_info_vram_total")
    vram_used = read_int_if_exists(device / "mem_info_vram_used")
    gtt_total = read_int_if_exists(device / "mem_info_gtt_total")
    gtt_used = read_int_if_exists(device / "mem_info_gtt_used")

    vram_free = (
        max(0, vram_total - vram_used)
        if vram_total is not None and vram_used is not None
        else None
    )
    gtt_free = (
        max(0, gtt_total - gtt_used)
        if gtt_total is not None and gtt_used is not None
        else None
    )

    return {
        "card": card.name,
        "vram_total_bytes": vram_total,
        "vram_used_bytes": vram_used,
        "vram_free_bytes": vram_free,
        "gtt_total_bytes": gtt_total,
        "gtt_used_bytes": gtt_used,
        "gtt_free_bytes": gtt_free,
    }


def read_kfd_health(paths: SystemPaths) -> dict[str, Any]:
    """Inspect KFD topology nodes to determine GPU/KFD availability."""
    nodes_dir = paths.sysfs_root / "class" / "kfd" / "kfd" / "topology" / "nodes"
    gpu_nodes: list[dict[str, Any]] = []
    if nodes_dir.is_dir():
        for node in sorted(nodes_dir.iterdir()):
            if not node.is_dir():
                continue
            gpu_id = read_int_if_exists(node / "gpu_id")
            if gpu_id is not None and gpu_id > 0:
                props_raw = read_text_if_exists(node / "properties") or ""
                props: dict[str, str] = {}
                for line in props_raw.splitlines():
                    parts = line.split(None, 1)
                    if len(parts) == 2:
                        props[parts[0]] = parts[1]
                gpu_nodes.append({
                    "node": node.name,
                    "gpu_id": gpu_id,
                    "gfx_target_version": props.get("gfx_target_version"),
                })

    card = find_amdgpu_card(paths)
    healthy = bool(gpu_nodes) and card is not None
    return {
        "healthy": healthy,
        "drm_card_present": card is not None,
        "kfd_gpu_nodes": len(gpu_nodes),
        "nodes": gpu_nodes,
    }


def read_gpu_sensors(paths: SystemPaths) -> dict[str, float | None]:
    """Read GPU temperature (Celsius) and power (Watts) from hwmon if present."""
    card = find_amdgpu_card(paths)
    if card is None:
        return {"temp_c": None, "power_w": None}
    hwmon_base = card / "device" / "hwmon"
    if not hwmon_base.is_dir():
        return {"temp_c": None, "power_w": None}

    temp_c: float | None = None
    power_w: float | None = None
    for hwmon in sorted(hwmon_base.iterdir()):
        if not hwmon.is_dir():
            continue
        if temp_c is None:
            for name in ("temp1_input", "temp2_input"):
                val = read_int_if_exists(hwmon / name)
                if val is not None:
                    temp_c = round(val / 1000.0, 1)
                    break
        if power_w is None:
            for name in ("power1_average", "power1_input"):
                val = read_int_if_exists(hwmon / name)
                if val is not None:
                    power_w = round(val / 1_000_000.0, 1)
                    break
    return {"temp_c": temp_c, "power_w": power_w}


def read_usb4_interfaces(paths: SystemPaths) -> list[dict[str, Any]]:
    """Discover USB4 / thunderbolt_net network interfaces from sysfs."""
    net_dir = paths.sysfs_root / "class" / "net"
    if not net_dir.is_dir():
        return []
    interfaces: list[dict[str, Any]] = []
    for iface in sorted(net_dir.iterdir()):
        if not iface.is_dir():
            continue
        name = iface.name
        driver_link = iface / "device" / "driver"
        driver_name = None
        if driver_link.is_symlink():
            driver_name = driver_link.resolve().name
        elif driver_link.exists():
            driver_name = read_text_if_exists(driver_link)

        is_usb4 = (
            name.startswith("thunderbolt")
            or name.startswith("usb4")
            or driver_name in ("thunderbolt-net", "thunderbolt_net")
        )
        if not is_usb4:
            continue

        interfaces.append({
            "name": name,
            "operstate": read_text_if_exists(iface / "operstate") or "unknown",
            "mtu": read_int_if_exists(iface / "mtu"),
            "speed_mbps": read_int_if_exists(iface / "speed"),
        })
    return interfaces


def read_usb4_link_mode(paths: SystemPaths) -> str:
    """Detect active USB4 link mode (usb4-ip or usb4-rdma)."""
    state = read_text_if_exists(paths.link_mode_file)
    if state in ("usb4-ip", "usb4-rdma"):
        return state
    modules = read_loaded_modules(paths)
    if "strix_rdma" in modules or "donnerkeule" in modules:
        return "usb4-rdma"
    return "usb4-ip"


def read_cgroup_system_slice_memory_max(paths: SystemPaths) -> str | None:
    """Read cgroup v2 strix-system.slice memory.max."""
    return read_text_if_exists(paths.cgroup_root / "strix-system.slice" / "memory.max")


def parse_loader_default(paths: SystemPaths) -> str | None:
    """Read the 'default' entry from systemd-boot loader.conf."""
    raw = read_text_if_exists(paths.loader_conf)
    if not raw:
        return None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split(None, 1)
        if len(parts) == 2 and parts[0] == "default":
            return parts[1].strip()
    return None


def slot_from_entry_name(entry: str) -> str | None:
    """Extract slot 'A' or 'B' from a loader entry name like strix-slot-a.conf."""
    lower = entry.lower()
    if lower.endswith(".conf"):
        lower = lower[:-5]
    if lower.endswith("-a") or lower.endswith("_a") or lower == "a":
        return "A"
    if lower.endswith("-b") or lower.endswith("_b") or lower == "b":
        return "B"
    return None


def read_active_slot(paths: SystemPaths) -> str | None:
    """Determine active A/B slot from state file, cmdline, or loader.conf."""
    state_slot = read_text_if_exists(paths.active_slot_file)
    if state_slot in ("A", "B"):
        return state_slot

    cmdline = read_cmdline(paths)
    cmd_slot = cmdline.get("strix.slot")
    if isinstance(cmd_slot, str) and cmd_slot.upper() in ("A", "B"):
        return cmd_slot.upper()

    default_entry = parse_loader_default(paths)
    if default_entry:
        return slot_from_entry_name(default_entry)

    return None
