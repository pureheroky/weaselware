from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

import _support  # noqa: F401
from PyInstaller.utils.win32.winmanifest import create_application_manifest

from scripts.package_metadata import APP_ID, metadata, write_metadata
from weaselware import __version__
from weaselware.platform_windows import APP_ID as RUNTIME_APP_ID

ROOT = Path(__file__).resolve().parents[1]


class PackageMetadataTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and shutil.which("ISCC.exe"), "Requires Windows and Inno Setup")
    def test_inno_unsigned_mode_does_not_require_the_release_signer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "fixture.txt").write_text("Packaging fixture", encoding="utf-8")
            command = [
                shutil.which("ISCC.exe"),
                "/Q",
                "/O-",  # Validate the script without producing an installer.
                "/DAppVersion=0.1.0",
                f"/DBundleDir={bundle}",
                f"/DBuildDir={root}",
                f"/DReleaseDir={root / 'release'}",
            ]
            for mode in ("0", "1"):
                with self.subTest(mode=mode):
                    result = subprocess.run(
                        [*command, f"/DSignedBuild={mode}", str(ROOT / "packaging/Weaselware.iss")],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=30,
                    )
                    diagnostic = result.stdout + result.stderr
                    if mode == "0":
                        self.assertEqual(result.returncode, 0, diagnostic)
                    else:
                        self.assertNotEqual(result.returncode, 0, diagnostic)
                        self.assertIn("SignTool", diagnostic)

    def test_native_reader_and_installer_reference_the_existing_bundled_icon(self):
        project = ROOT / "native/Weaselware.Sensors/Weaselware.Sensors.csproj"
        native_icon = ElementTree.parse(project).findtext(".//ApplicationIcon")
        installer = ROOT / "packaging/Weaselware.iss"
        setup_icon = re.search(r"^SetupIconFile=(.+)$", installer.read_text(), re.MULTILINE).group(1)
        master = (ROOT / "src/weaselware/assets/weaselware.ico").resolve()
        for origin, relative in ((project, native_icon), (installer, setup_icon)):
            path = (origin.parent / relative.strip().replace("\\", "/")).resolve()
            self.assertTrue(path.is_file())
            self.assertEqual(path, master)

    def test_release_and_runtime_versions_and_identities_agree(self):
        data = metadata(ROOT)
        self.assertEqual(data["version"], __version__)
        self.assertEqual(data["app_id"], RUNTIME_APP_ID)

    def test_windows_rejects_non_numeric_or_overflowing_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for version in ("1.2.3rc1", "1.2", "1.2.3.4", "65536.0.0", "١.٢.٣"):
                with self.subTest(version=version):
                    (root / "pyproject.toml").write_text(
                        f'[project]\nversion = "{version}"\n', encoding="utf-8"
                    )
                    with self.assertRaises(ValueError):
                        metadata(root)

    def test_generation_changes_version_without_changing_privileges_or_dpi(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "packaging").mkdir()
            shutil.copyfile(ROOT / "packaging/windows.manifest", root / "packaging/windows.manifest")
            (root / "pyproject.toml").write_text('[project]\nversion = "12.34.56"\n')
            output = root / "output"
            write_metadata(root, output)
            data = json.loads((output / "package.json").read_text())
            self.assertEqual(data["file_version"], "12.34.56.0")
            self.assertEqual(data["version_tuple"], [12, 34, 56, 0])
            resource = (output / "version_info.txt").read_text()
            self.assertIn("filevers=(12, 34, 56, 0)", resource)
            compile(resource, "version_info.txt", "eval")
            assembly = ElementTree.parse(output / "windows.manifest").getroot()
            identity = assembly.find("{urn:schemas-microsoft-com:asm.v1}assemblyIdentity")
            self.assertEqual(identity.get("name"), APP_ID)
            self.assertEqual(identity.get("version"), "12.34.56.0")
            privileges = assembly.find(".//{urn:schemas-microsoft-com:asm.v3}requestedExecutionLevel")
            self.assertEqual(privileges.get("level"), "asInvoker")
            dpi = assembly.find(".//{http://schemas.microsoft.com/SMI/2016/WindowsSettings}dpiAwareness")
            self.assertEqual(dpi.text, "PerMonitorV2")
            # Exercise the actual consumer on Linux as well as Windows. An XML
            # parser alone also accepts prefixes that PyInstaller rejects.
            packaged = ElementTree.fromstring(
                create_application_manifest((output / "windows.manifest").read_bytes())
            )
            levels = packaged.findall(".//{urn:schemas-microsoft-com:asm.v3}requestedExecutionLevel")
            self.assertEqual(len(levels), 1)
            self.assertEqual(levels[0].get("level"), "asInvoker")
            self.assertEqual(
                packaged.find("{urn:schemas-microsoft-com:asm.v1}assemblyIdentity").get("version"),
                "12.34.56.0",
            )
