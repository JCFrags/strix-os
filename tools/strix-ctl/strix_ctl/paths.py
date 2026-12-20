"""Injectable system paths, atomic file I/O, and command execution helpers."""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence


CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class SystemPaths:
    """Configurable root paths for sysfs, procfs, boot, and state directories."""

    sysfs_root: Path = Path("/sys")
    proc_root: Path = Path("/proc")
    boot_root: Path = Path("/boot")
    state_dir: Path = Path("/var/lib/strix")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "SystemPaths":
        source = os.environ if env is None else env
        return cls(
            sysfs_root=Path(source.get("STRIX_SYSFS_ROOT", "/sys")),
            proc_root=Path(source.get("STRIX_PROC_ROOT", "/proc")),
            boot_root=Path(source.get("STRIX_BOOT_ROOT", "/boot")),
            state_dir=Path(source.get("STRIX_STATE_DIR", "/var/lib/strix")),
        )

    @property
    def cgroup_root(self) -> Path:
        return self.sysfs_root / "fs" / "cgroup"

    @property
    def loader_conf(self) -> Path:
        return self.boot_root / "loader" / "loader.conf"

    @property
    def loader_entries_dir(self) -> Path:
        return self.boot_root / "loader" / "entries"

    @property
    def link_mode_file(self) -> Path:
        return self.state_dir / "link-mode"

    @property
    def active_slot_file(self) -> Path:
        return self.state_dir / "active-slot"


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write text to a file using a same-directory temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def default_command_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Execute a system command and capture stdout/stderr."""
    return subprocess.run(
        list(cmd),
        check=False,
        capture_output=True,
        text=True,
    )
