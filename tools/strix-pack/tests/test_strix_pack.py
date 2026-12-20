"""Comprehensive unittest suite for strix-pack and strix-load-bench."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = Path(__file__).resolve().parent.parent
CLI_BIN = TOOLS_DIR / "strix-pack"
BENCH_DIR = TOOLS_DIR / "bench"
BENCH_BIN = BENCH_DIR / "strix-load-bench"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from strix_pack.format import DEFAULT_ALIGNMENT, HEADER_SIZE, MAGIC  # noqa: E402
from strix_pack.packer import inspect_pack, pack_shards, verify_pack  # noqa: E402


class TestStrixPack(unittest.TestCase):
    def test_default_2mib_alignment_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            shard_a = tmp_path / "shard_a.bin"
            shard_b = tmp_path / "shard_b.bin"
            shard_a.write_bytes(b"alpha" * 100)
            shard_b.write_bytes(b"bravo" * 250)
            out_pack = tmp_path / "model.strixpack"

            packed = pack_shards([shard_a, shard_b], out_pack)
            self.assertEqual(packed["alignment"], DEFAULT_ALIGNMENT)
            self.assertEqual(packed["shard_count"], 2)
            self.assertEqual(packed["data_offset"], DEFAULT_ALIGNMENT)
            self.assertEqual(packed["total_size"], DEFAULT_ALIGNMENT * 3)

            inspected = inspect_pack(out_pack)
            self.assertEqual(inspected["alignment"], DEFAULT_ALIGNMENT)
            self.assertEqual(len(inspected["shards"]), 2)
            for shard in inspected["shards"]:
                self.assertEqual(shard["offset"] % DEFAULT_ALIGNMENT, 0)
                self.assertEqual(shard["padded_size"] % DEFAULT_ALIGNMENT, 0)

            verified = verify_pack(out_pack)
            self.assertTrue(verified["ok"], verified["errors"])
            self.assertEqual(verified["shards_verified"], 2)
            self.assertEqual(verified["errors"], [])

    def test_directory_pack_and_custom_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "weights"
            (src_dir / "nested").mkdir(parents=True)
            (src_dir / "01.bin").write_bytes(os.urandom(5000))
            (src_dir / "nested" / "02.bin").write_bytes(os.urandom(8192))
            out_pack = tmp_path / "dir.strixpack"

            packed = pack_shards([src_dir], out_pack, alignment=4096)
            self.assertEqual(packed["alignment"], 4096)
            self.assertEqual([s["name"] for s in packed["shards"]], ["01.bin", "nested/02.bin"])

            verified = verify_pack(out_pack)
            self.assertTrue(verified["ok"], verified["errors"])
            self.assertEqual(verified["shards_verified"], 2)

    def test_corruption_detection_fails_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            shard = tmp_path / "weights.bin"
            shard.write_bytes(b"\x55" * 10000)
            out_pack = tmp_path / "corrupt.strixpack"

            pack_shards([shard], out_pack, alignment=4096)
            info = inspect_pack(out_pack)
            shard_offset = info["shards"][0]["offset"]

            # Flip one byte inside the shard payload
            data = bytearray(out_pack.read_bytes())
            data[shard_offset + 123] ^= 0xFF
            out_pack.write_bytes(data)

            verified = verify_pack(out_pack)
            self.assertFalse(verified["ok"])
            self.assertTrue(
                any("SHA-256 mismatch" in err for err in verified["errors"]),
                verified["errors"],
            )

            # CLI verify must exit non-zero
            proc = subprocess.run(
                [sys.executable, str(CLI_BIN), "verify", str(out_pack), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])

    def test_bad_magic_fails_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.strixpack"
            bad.write_bytes(b"NOTSTRIX" + b"\x00" * (HEADER_SIZE - 8))
            verified = verify_pack(bad)
            self.assertFalse(verified["ok"])
            self.assertTrue(any("invalid magic" in e for e in verified["errors"]))

    def test_cli_json_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            s1 = tmp_path / "part1.bin"
            s1.write_bytes(b"hello strix-os" * 64)
            out_pack = tmp_path / "cli.strixpack"

            p_pack = subprocess.run(
                [
                    sys.executable,
                    str(CLI_BIN),
                    "pack",
                    str(s1),
                    "-o",
                    str(out_pack),
                    "--align",
                    "4096",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            pack_json = json.loads(p_pack.stdout)
            self.assertEqual(pack_json["shard_count"], 1)
            self.assertEqual(out_pack.read_bytes()[:8], MAGIC)

            p_inspect = subprocess.run(
                [sys.executable, str(CLI_BIN), "inspect", str(out_pack), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            inspect_json = json.loads(p_inspect.stdout)
            self.assertEqual(inspect_json["shards"][0]["name"], "part1.bin")

            p_verify = subprocess.run(
                [sys.executable, str(CLI_BIN), "verify", str(out_pack), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            verify_json = json.loads(p_verify.stdout)
            self.assertTrue(verify_json["ok"])
            self.assertEqual(verify_json["shards_verified"], 1)

    def test_c_bench_build_and_run(self) -> None:
        build = subprocess.run(
            ["make", "-C", str(BENCH_DIR), "clean", "all"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(build.returncode, 0, f"make failed:\n{build.stdout}\n{build.stderr}")
        self.assertTrue(BENCH_BIN.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            s1 = tmp_path / "w0.bin"
            s2 = tmp_path / "w1.bin"
            s1.write_bytes(b"\x11" * 16384)
            s2.write_bytes(b"\x22" * 24576)
            out_pack = tmp_path / "bench.strixpack"
            packed = pack_shards([s1, s2], out_pack, alignment=DEFAULT_ALIGNMENT)
            expected_payload_bytes = packed["total_size"] - packed["data_offset"]

            run_json = subprocess.run(
                [str(BENCH_BIN), str(out_pack), "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            res = json.loads(run_json.stdout)
            self.assertEqual(res["bytes_read"], expected_payload_bytes)
            self.assertEqual(res["alignment"], DEFAULT_ALIGNMENT)
            self.assertEqual(res["shards"], 2)
            self.assertIn(
                res["mode"],
                {
                    "io_uring+O_DIRECT",
                    "io_uring+buffered",
                    "pread+O_DIRECT",
                    "pread+buffered",
                },
            )
            self.assertGreaterEqual(res["elapsed_sec"], 0.0)
            self.assertGreaterEqual(res["gib_per_sec"], 0.0)

            run_text = subprocess.run(
                [str(BENCH_BIN), str(out_pack)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("mode=", run_text.stdout)
            self.assertIn("throughput_gib_s=", run_text.stdout)


if __name__ == "__main__":
    unittest.main()
