"""Command-line interface for strix-ctl."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .commands import (
    cmd_doctor,
    cmd_link,
    cmd_rollback,
    cmd_status,
    format_doctor,
    format_link,
    format_rollback,
    format_status,
)
from .paths import CommandRunner, SystemPaths, default_command_runner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="strix-ctl",
        description="Appliance control and diagnostics CLI for strix-os.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON output.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # status
    p_status = subparsers.add_parser(
        "status",
        help="Show VRAM/GTT headroom, boot profile, KFD/GPU health, sensors, USB4 mode, and A/B slot.",
    )
    p_status.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")

    # doctor
    p_doctor = subparsers.add_parser(
        "doctor",
        help="Verify BIOS UMA carveout, kernel boot flags, sysctls, cgroup v2 limits, and USB4 link state.",
    )
    p_doctor.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")

    # link
    p_link = subparsers.add_parser(
        "link",
        help="Inspect or switch dual-node USB4 data-plane mode (usb4-ip vs usb4-rdma).",
    )
    p_link.add_argument(
        "action",
        choices=("status", "usb4-ip", "usb4-rdma"),
        help="Show link status or switch data-plane mode.",
    )
    p_link.add_argument("--dry-run", action="store_true", help="Print planned actions without executing.")
    p_link.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")

    # rollback
    p_rollback = subparsers.add_parser(
        "rollback",
        help="Atomically flip the A/B boot slot in loader.conf and state file.",
    )
    p_rollback.add_argument("--dry-run", action="store_true", help="Verify target slot without modifying files or rebooting.")
    p_rollback.add_argument("--no-reboot", action="store_true", help="Flip A/B slot without initiating a reboot.")
    p_rollback.add_argument("--json", action="store_true", dest="json_output", help="Emit JSON output.")

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    paths: SystemPaths | None = None,
    runner: CommandRunner = default_command_runner,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    resolved_paths = paths if paths is not None else SystemPaths.from_env()

    if args.command == "status":
        code, data = cmd_status(resolved_paths)
        text = format_status(data)
    elif args.command == "doctor":
        code, data = cmd_doctor(resolved_paths)
        text = format_doctor(data)
    elif args.command == "link":
        code, data = cmd_link(
            resolved_paths,
            args.action,
            dry_run=args.dry_run,
            runner=runner,
        )
        text = format_link(data)
    elif args.command == "rollback":
        code, data = cmd_rollback(
            resolved_paths,
            dry_run=args.dry_run,
            no_reboot=args.no_reboot,
            runner=runner,
        )
        text = format_rollback(data)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    if args.json_output:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(text)

    return code


if __name__ == "__main__":
    sys.exit(main())
