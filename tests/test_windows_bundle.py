from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401

from scripts.check_windows_bundle import ASSET_ROOT, DATA_FILES, NATIVE_FILES, audit, pe_machine
from weaselware.providers.pawnio import MODULE_HASHES

ROOT = Path(__file__).resolve().parents[1]


def image(machine=0x8664):
    # Minimal DOS + COFF fixture; not a runnable application.
    dos = bytearray(64)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 60, 64)
    return bytes(dos) + struct.pack("<4sHHIIIHH", b"PE\0\0", machine, 0, 0, 0, 0, 0, 0)


class WindowsBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bundle = Path(self.temp.name) / "Weaselware application Ω"

    def tearDown(self):
        self.temp.cleanup()

    def put(self, path, data=b"fixture"):
        target = self.bundle / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def complete_fixture(self):
        self.put("Weaselware.exe", image())
        self.put("hardware/Weaselware.Sensors.exe", image())
        for name in NATIVE_FILES:
            self.put(
                "_internal/PySide6/plugins/platforms/" + name
                if name == "qwindows.dll"
                else "_internal/" + name,
                image(),
            )
        for relative in DATA_FILES:
            self.put(relative)
        source = ROOT / "src/weaselware/assets/hardware/pawnio"
        for file in source.rglob("*"):
            if file.is_file():
                target = self.bundle / ASSET_ROOT / file.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, target)

    def test_payload_presence_is_separate_from_signature_and_launch_verification(self):
        self.complete_fixture()
        report = audit(self.bundle)
        self.assertTrue(report["passed"], report["errors"])
        self.assertIn("Signature trust and actual launch require separate Windows tests", report["scope"])

    def test_missing_native_windows_plugin_and_msvc_runtime_are_reported(self):
        self.complete_fixture()
        (self.bundle / "_internal/PySide6/plugins/platforms/qwindows.dll").unlink()
        (self.bundle / "_internal/msvcp140.dll").unlink()
        report = audit(self.bundle)
        self.assertFalse(report["passed"])
        self.assertTrue(any("qwindows.dll" in error for error in report["errors"]))
        self.assertTrue(any("msvcp140.dll" in error for error in report["errors"]))

    def test_wrong_architecture_and_truncated_python_runtime_fail(self):
        self.complete_fixture()
        self.put("Weaselware.exe", image(machine=0x14C))
        self.put("_internal/python313.dll", b"MZtruncated")
        report = audit(self.bundle)
        self.assertFalse(report["passed"])
        self.assertTrue(any("x64 native code" in error for error in report["errors"]))
        self.assertTrue(any("Invalid native file" in error for error in report["errors"]))

    def test_changed_module_and_missing_corresponding_source_fail(self):
        self.complete_fixture()
        name = next(iter(MODULE_HASHES))
        self.put(ASSET_ROOT / name, b"changed module")
        (self.bundle / ASSET_ROOT / "source" / (Path(name).stem + ".p")).unlink()
        report = audit(self.bundle)
        self.assertFalse(report["passed"])
        self.assertTrue(any("Changed PawnIO module" in error for error in report["errors"]))
        source_path = str(ASSET_ROOT / "source" / (Path(name).stem + ".p"))
        self.assertTrue(any(source_path in error for error in report["errors"]))

    def test_invalid_pe_offsets_are_rejected(self):
        path = self.put("bad.exe", image())
        header = bytearray(image())
        struct.pack_into("<I", header, 60, 2**31)
        path.write_bytes(header)
        with self.assertRaisesRegex(ValueError, "offset"):
            pe_machine(path)

    def test_command_emits_a_failure_report_for_an_incomplete_payload(self):
        output = Path(self.temp.name) / "evidence" / "bundle.json"
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/check_windows_bundle.py"),
                str(self.bundle),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads(output.read_text())
        self.assertFalse(report["passed"])
        self.assertIn("Missing", report["errors"][0])
