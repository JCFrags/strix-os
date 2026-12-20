"""Command-line interface for strix-pack."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .format import DEFAULT_ALIGNMENT
from .packer import inspect_pack, pack_shards, verify_pack


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="strix-pack",
        description="Pack, inspect, and verify 2 MiB-aligned .strixpack model files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pack = sub.add_parser("pack", help="Pack input files/directories into a .strixpack")
    p_pack.add_argument("inputs", nargs="+", help="Input files or directories")
    p_pack.add_argument("-o", "--output", required=True, help="Output .strixpack path")
    p_pack.add_argument(
        "--align",
        type=int,
        default=DEFAULT_ALIGNMENT,
        help=f"Shard alignment in bytes (power of two >= 4096, default {DEFAULT_ALIGNMENT})",
    )
    p_pack.add_argument("--json", action="store_true", help="Emit JSON output")

    p_inspect = sub.add_parser("inspect", help="Inspect .strixpack header and shards")
    p_inspect.add_argument("file", help="Path to .strixpack file")
    p_inspect.add_argument("--json", action="store_true", help="Emit JSON output")

    p_verify = sub.add_parser("verify", help="Verify .strixpack alignment, bounds, and SHA-256s")
    p_verify.add_argument("file", help="Path to .strixpack file")
    p_verify.add_argument("--json", action="store_true", help="Emit JSON output")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "pack":
            res = pack_shards(args.inputs, args.output, alignment=args.align)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"Packed {res['shard_count']} shard(s) -> {res['output']} "
                    f"({res['total_size']} bytes, align={res['alignment']})"
                )
            return 0

        if args.command == "inspect":
            res = inspect_pack(args.file)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(f"File:        {res['path']}")
                print(f"Version:     {res['version']}")
                print(f"Alignment:   {res['alignment']} bytes")
                print(f"Data offset: {res['data_offset']}")
                print(f"Total size:  {res['total_size']} bytes (file={res['file_size']})")
                print(f"Shards:      {res['shard_count']}")
                for s in res["shards"]:
                    print(
                        f"  - {s['name']}: offset={s['offset']} "
                        f"size={s['size']} padded={s['padded_size']} "
                        f"sha256={s['sha256'][:16]}..."
                    )
            return 0

        if args.command == "verify":
            res = verify_pack(args.file)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                if res["ok"]:
                    print(
                        f"OK: {res['path']} "
                        f"({res['shards_verified']} shard(s) verified, align={res['alignment']})"
                    )
                else:
                    print(f"FAIL: {res['path']}", file=sys.stderr)
                    for err in res["errors"]:
                        print(f"  - {err}", file=sys.stderr)
            return 0 if res["ok"] else 1

    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
