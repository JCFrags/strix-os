"""Comprehensive unit tests for strix-ctl subcommands and CLI."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Sequence

TOOL_DIR = Path(__file__).resolve().parents[1]
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

from strix_ctl.cli import main  # noqa: E402
from strix_ctl.commands import cmd_doctor, cmd_link, cmd_rollback, cmd_status  # noqa: E402
from strix_ctl.paths import SystemPaths  # noqa: E402


MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class FakeRunner:
    """Records commands and returns configurable CompletedProcess results."""

    def __init__(self, fail_on: set[str] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail_on = fail_on or set()

    def __call__(self, cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        cmd_list = list(cmd)
        self.calls.append(cmd_list)
        joined = " ".join(cmd_list)
        if joined in self.fail_on:
            return subprocess.CompletedProcess(cmd_list, 1, "", "simulated failure")
        return subprocess.CompletedProcess(cmd_list, 0, "ok\n", "")


class StrixCtlTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.paths = SystemPaths(
            sysfs_root=self.root / "sys",
            proc_root=self.root / "proc",
            boot_root=self.root / "boot",
            state_dir=self.root / "state",
        )
        self._populate_healthy_strix_max()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _populate_healthy_strix_max(self) -> None:
        p = self.paths
        # /proc
        _write(
            p.proc_root / "cmdline",
            "BOOT_IMAGE=/vmlinuz amd_iommu=off amd_pstate=active "
            "processor.max_cstate=1 transparent_hugepage=madvise "
            "amdgpu.gpu_recovery=1 ttm.pages_limit=31457280 ttm.page_pool_size=31457280\n",
        )
        _write(p.proc_root / "sys" / "vm" / "swappiness", "0\n")
        _write(p.proc_root / "modules", "amdgpu 12345 0 - Live 0x0\nthunderbolt_net 6789 0 - Live 0x0\n")

        # DRM + hwmon (512 MiB UMA carveout, 120 GiB GTT)
        dev = p.sysfs_root / "class" / "drm" / "card0" / "device"
        _write(dev / "vendor", "0x1002\n")
        _write(dev / "mem_info_vram_total", str(512 * MIB))
        _write(dev / "mem_info_vram_used", str(128 * MIB))
        _write(dev / "mem_info_gtt_total", str(120 * GIB))
        _write(dev / "mem_info_gtt_used", str(20 * GIB))
        _write(dev / "hwmon" / "hwmon0" / "temp1_input", "54000\n")
        _write(dev / "hwmon" / "hwmon0" / "power1_average", "85500000\n")

        # KFD topology
        kfd_node = p.sysfs_root / "class" / "kfd" / "kfd" / "topology" / "nodes" / "1"
        _write(kfd_node / "gpu_id", "12345\n")
        _write(kfd_node / "properties", "gfx_target_version 110501\n")

        # cgroup v2 strix-system.slice
        _write(p.cgroup_root / "strix-system.slice" / "memory.max", str(4 * GIB) + "\n")

        # USB4 network interface
        tb0 = p.sysfs_root / "class" / "net" / "thunderbolt0"
        _write(tb0 / "operstate", "up\n")
        _write(tb0 / "mtu", "9000\n")
        _write(tb0 / "speed", "40000\n")

        # Boot loader + state
        _write(p.loader_conf, "timeout 3\ndefault strix-slot-a.conf\n")
        _write(p.loader_entries_dir / "strix-slot-a.conf", "title Strix OS Slot A\n")
        _write(p.loader_entries_dir / "strix-slot-b.conf", "title Strix OS Slot B\n")
        _write(p.active_slot_file, "A\n")
        _write(p.link_mode_file, "usb4-ip\n")

    # --- status tests ---

    def test_status_healthy_strix_max(self) -> None:
        code, data = cmd_status(self.paths)
        self.assertEqual(code, 0)
        self.assertEqual(data["boot_profile"], "strix-max")
        self.assertTrue(data["iommu_off"])
        self.assertEqual(data["active_slot"], "A")
        self.assertEqual(data["memory"]["vram_total_mib"], 512.0)
        self.assertEqual(data["memory"]["vram_free_mib"], 384.0)
        self.assertEqual(data["memory"]["gtt_total_mib"], 122880.0)
        self.assertTrue(data["kfd"]["healthy"])
        self.assertEqual(data["sensors"]["temp_c"], 54.0)
        self.assertEqual(data["sensors"]["power_w"], 85.5)
        self.assertEqual(data["usb4"]["mode"], "usb4-ip")
        self.assertEqual(len(data["usb4"]["interfaces"]), 1)
        self.assertEqual(data["usb4"]["interfaces"][0]["name"], "thunderbolt0")

    def test_status_detects_strix_safe_profile(self) -> None:
        _write(self.paths.proc_root / "cmdline", "amd_pstate=active transparent_hugepage=always\n")
        code, data = cmd_status(self.paths)
        self.assertEqual(code, 0)
        self.assertEqual(data["boot_profile"], "strix-safe")
        self.assertFalse(data["iommu_off"])

    # --- doctor tests ---

    def test_doctor_all_pass(self) -> None:
        code, data = cmd_doctor(self.paths)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["failed"], 0)

    def test_doctor_fails_when_uma_exceeds_512_mib(self) -> None:
        dev = self.paths.sysfs_root / "class" / "drm" / "card0" / "device"
        _write(dev / "mem_info_vram_total", str(4 * GIB))
        code, data = cmd_doctor(self.paths)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertFalse(by_name["bios_uma_carveout"]["ok"])
        self.assertIn("512 MiB", by_name["bios_uma_carveout"]["detail"])

    def test_doctor_fails_on_nonzero_swappiness_and_unbounded_cgroup(self) -> None:
        _write(self.paths.proc_root / "sys" / "vm" / "swappiness", "60\n")
        _write(self.paths.cgroup_root / "strix-system.slice" / "memory.max", "max\n")
        code, data = cmd_doctor(self.paths)
        self.assertEqual(code, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertFalse(by_name["vm_swappiness"]["ok"])
        self.assertFalse(by_name["cgroup_system_slice_memory_max"]["ok"])

    def test_doctor_usb4_rdma_mode_passes_when_loaded(self) -> None:
        _write(self.paths.link_mode_file, "usb4-rdma\n")
        _write(self.paths.proc_root / "modules", "amdgpu 123 0 - Live 0x0\nthunderbolt_ibverbs 456 0 - Live 0x0\n")
        code, data = cmd_doctor(self.paths)
        self.assertEqual(code, 0)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertTrue(by_name["usb4_link_state"]["ok"])

    # --- link tests ---

    def test_link_status(self) -> None:
        code, data = cmd_link(self.paths, "status")
        self.assertEqual(code, 0)
        self.assertEqual(data["mode"], "usb4-ip")
        self.assertTrue(data["modules"]["thunderbolt_net"])
        self.assertFalse(data["modules"]["thunderbolt_ibverbs"])

    def test_link_usb4_rdma_blocked_when_iommu_on(self) -> None:
        _write(self.paths.proc_root / "cmdline", "amd_pstate=active transparent_hugepage=always\n")
        runner = FakeRunner()
        code, data = cmd_link(self.paths, "usb4-rdma", runner=runner)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertIn("amd_iommu=off", data["error"])
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.paths.link_mode_file.read_text(encoding="utf-8").strip(), "usb4-ip")

    def test_link_usb4_rdma_dry_run(self) -> None:
        runner = FakeRunner()
        code, data = cmd_link(self.paths, "usb4-rdma", dry_run=True, runner=runner)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertTrue(data["dry_run"])
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.paths.link_mode_file.read_text(encoding="utf-8").strip(), "usb4-ip")

    def test_link_switch_rdma_and_back_to_ip(self) -> None:
        runner = FakeRunner()
        code, data = cmd_link(self.paths, "usb4-rdma", runner=runner)
        self.assertEqual(code, 0)
        self.assertEqual(data["mode"], "usb4-rdma")
        self.assertEqual(
            runner.calls,
            [["modprobe", "-r", "thunderbolt_net"], ["modprobe", "thunderbolt_ibverbs"]],
        )
        self.assertEqual(self.paths.link_mode_file.read_text(encoding="utf-8").strip(), "usb4-rdma")

        runner2 = FakeRunner()
        code2, data2 = cmd_link(self.paths, "usb4-ip", runner=runner2)
        self.assertEqual(code2, 0)
        self.assertEqual(data2["mode"], "usb4-ip")
        self.assertEqual(
            runner2.calls,
            [["modprobe", "-r", "thunderbolt_ibverbs"], ["modprobe", "thunderbolt_net"]],
        )
        self.assertEqual(self.paths.link_mode_file.read_text(encoding="utf-8").strip(), "usb4-ip")

    # --- rollback tests ---

    def test_rollback_flips_a_to_b_and_back_to_a_no_reboot(self) -> None:
        runner = FakeRunner()
        code, data = cmd_rollback(self.paths, no_reboot=True, runner=runner)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["previous_slot"], "A")
        self.assertEqual(data["active_slot"], "B")
        self.assertEqual(data["target_entry"], "strix-slot-b.conf")
        self.assertFalse(data["reboot_triggered"])
        self.assertEqual(runner.calls, [])
        self.assertIn("default strix-slot-b.conf", self.paths.loader_conf.read_text(encoding="utf-8"))
        self.assertEqual(self.paths.active_slot_file.read_text(encoding="utf-8").strip(), "B")

        code2, data2 = cmd_rollback(self.paths, no_reboot=True, runner=runner)
        self.assertEqual(code2, 0)
        self.assertEqual(data2["previous_slot"], "B")
        self.assertEqual(data2["active_slot"], "A")
        self.assertIn("default strix-slot-a.conf", self.paths.loader_conf.read_text(encoding="utf-8"))
        self.assertEqual(self.paths.active_slot_file.read_text(encoding="utf-8").strip(), "A")

    def test_rollback_dry_run_does_not_modify_files(self) -> None:
        runner = FakeRunner()
        code, data = cmd_rollback(self.paths, dry_run=True, runner=runner)
        self.assertEqual(code, 0)
        self.assertTrue(data["dry_run"])
        self.assertEqual(runner.calls, [])
        self.assertIn("default strix-slot-a.conf", self.paths.loader_conf.read_text(encoding="utf-8"))
        self.assertEqual(self.paths.active_slot_file.read_text(encoding="utf-8").strip(), "A")

    def test_rollback_fails_if_target_entry_missing(self) -> None:
        (self.paths.loader_entries_dir / "strix-slot-b.conf").unlink()
        runner = FakeRunner()
        code, data = cmd_rollback(self.paths, no_reboot=True, runner=runner)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertIn("not found", data["error"])
        self.assertEqual(self.paths.active_slot_file.read_text(encoding="utf-8").strip(), "A")

    def test_rollback_triggers_reboot_by_default(self) -> None:
        runner = FakeRunner()
        code, data = cmd_rollback(self.paths, runner=runner)
        self.assertEqual(code, 0)
        self.assertTrue(data["reboot_triggered"])
        self.assertEqual(runner.calls, [["systemctl", "reboot"]])

    # --- CLI & JSON output tests ---

    def test_cli_json_output_in_process(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["status", "--json"], paths=self.paths)
        self.assertEqual(code, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["boot_profile"], "strix-max")
        self.assertEqual(parsed["active_slot"], "A")

    def test_cli_entrypoint_subprocess_with_env_vars(self) -> None:
        env = os.environ.copy()
        env.update({
            "STRIX_SYSFS_ROOT": str(self.paths.sysfs_root),
            "STRIX_PROC_ROOT": str(self.paths.proc_root),
            "STRIX_BOOT_ROOT": str(self.paths.boot_root),
            "STRIX_STATE_DIR": str(self.paths.state_dir),
        })
        res = subprocess.run(
            [sys.executable, str(TOOL_DIR / "strix-ctl"), "doctor", "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        parsed = json.loads(res.stdout)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["failed"], 0)


if __name__ == "__main__":
    unittest.main()
