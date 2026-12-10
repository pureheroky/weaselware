"""Check a frozen Windows payload before installation; does not execute its code."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

from weaselware.providers.pawnio import MODULE_HASHES

NATIVE_FILES = (
    "python313.dll",
    "python3.dll",
    "_ctypes.pyd",
    "unicodedata.pyd",
    "libffi-8.dll",
    "_psutil_windows.pyd",
    "QtCore.pyd",
    "QtGui.pyd",
    "QtWidgets.pyd",
    "QtSvg.pyd",
    "Qt6Core.dll",
    "Qt6Gui.dll",
    "Qt6Widgets.dll",
    "Qt6Svg.dll",
    "qwindows.dll",
    "msvcp140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)
DATA_FILES = (
    "LICENSE",
    "THIRD-PARTY-NOTICES.txt",
    "_internal/weaselware/assets/weasel.svg",
    "_internal/weaselware/assets/weaselware.ico",
    "_internal/weaselware/assets/fonts/InterVariable.ttf",
    "_internal/weaselware/assets/fonts/OFL.txt",
    "_internal/weaselware/assets/hardware/pawnio/COPYING.txt",
    "_internal/weaselware/assets/hardware/pawnio/NOTICE.txt",
    "hardware/LibreHardwareMonitorLib.dll",
    "hardware/licenses/LibreHardwareMonitor-LICENSE.txt",
    "hardware/licenses/LibreHardwareMonitor-0.9.6-source.zip",
)
ASSET_ROOT = Path("_internal/weaselware/assets/hardware/pawnio")


def pe_machine(path):
    """Return the COFF machine, rejecting malformed/truncated DOS and PE headers."""
    with path.open("rb") as source:
        header = source.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError("Not a Windows executable image")
        offset = struct.unpack_from("<I", header, 60)[0]
        if offset < 64 or offset > path.stat().st_size - 24:
            raise ValueError("Invalid PE header offset")
        source.seek(offset)
        coff = source.read(24)
        if len(coff) != 24 or coff[:4] != b"PE\0\0":
            raise ValueError("Invalid PE signature")
        return struct.unpack_from("<H", coff, 4)[0]


def audit(bundle):
    bundle = Path(bundle)
    errors = []
    checked = []

    def require(path):
        target = bundle / path
        if not target.is_file() or target.stat().st_size == 0:
            errors.append(f"Missing or empty file: {path}")
            return None
        checked.append(str(path))
        return target

    def x64(target):
        try:
            machine = pe_machine(target)
            if machine != 0x8664:
                errors.append(
                    f"Expected x64 native code: {target.relative_to(bundle)} (machine 0x{machine:04x})"
                )
        except (OSError, ValueError, struct.error) as error:
            errors.append(f"Invalid native file: {target.relative_to(bundle)}: {error}")

    for relative in (Path("Weaselware.exe"), Path("hardware/Weaselware.Sensors.exe")):
        if target := require(relative):
            x64(target)
    runtime = bundle / "_internal"
    names = {}
    if runtime.is_dir():
        for path in runtime.rglob("*"):
            if path.is_file():
                names.setdefault(path.name.casefold(), []).append(path)
    for name in NATIVE_FILES:
        matches = names.get(name.casefold(), ())
        if not matches:
            errors.append(f"Missing bundled runtime component: {name}")
        for target in matches:
            checked.append(str(target.relative_to(bundle)))
            x64(target)
    for relative in DATA_FILES:
        require(Path(relative))
    for name, expected in MODULE_HASHES.items():
        if target := require(ASSET_ROOT / name):
            if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                errors.append(f"Changed PawnIO module: {name}")
        require(ASSET_ROOT / "source" / (Path(name).stem + ".p"))
    for name in ("core.inc", "native.inc", "ntstatus.inc", "pawnio.inc"):
        require(ASSET_ROOT / "source/include" / name)
    return {
        "application": "Weaselware",
        "target": "windows-x64",
        "passed": not errors,
        "scope": "Payload presence, required PE architecture and pinned module integrity. Signature trust and actual launch require separate Windows tests.",
        "checked_files": sorted(set(checked)),
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = audit(args.bundle)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
