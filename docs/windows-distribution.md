# Windows distribution

End users receive `Weaselware-<version>-windows-x64-Setup.exe`, install it once, and launch the weasel icon from Start or the desktop. Python, uv, PowerShell and a developer environment are not part of this flow. Python, Qt, psutil, Inter, the sensor helper and application assets are bundled. The helper targets Windows .NET Framework 4.7.2+. CPU/board access can additionally require the signed PawnIO driver and administrator rights; driver setup is a separate explicit user action in Sensors.

The target is Windows 10 1809+ and Windows 11 on x64 PCs, matching the bundled
[Qt platform requirements](https://doc.qt.io/qt-6/supported-platforms.html).
32-bit Windows and native ARM64 packages are not provided. Availability of
protected hardware readings is separate from application installation.
PySide6 is constrained below 6.13 because Qt identifies 6.12 as its last series
supporting Windows 10; routine dependency updates must preserve this requirement
until the product's supported Windows versions change.

Builds are configured in the public
[GitHub repository](https://github.com/pureheroky/weaselware). Check
[Actions](https://github.com/pureheroky/weaselware/actions) for the actual result
of each Windows build. There is no published signed installer or signing
certificate configured. A successful Windows build and validation run are
required before an executable can be distributed.

The public [0.1.1 release](https://github.com/pureheroky/weaselware/releases/tag/v0.1.1)
is marked Latest and provides a [direct installer download](https://github.com/pureheroky/weaselware/releases/latest/download/Weaselware-0.1.1-windows-x64-Setup-unsigned.exe),
`SHA256SUMS.txt` and `native-signatures.json`. GitHub login is not required for
these public release assets. The installer is unsigned; publishing it does not
resolve Windows policy blocks or establish a trusted publisher signature.

The [verified test build](https://github.com/pureheroky/weaselware/actions/runs/48632390228)
passed on 10 December 2026 using the hosted Windows Server 2025 x64 image.
Its `Weaselware-windows-test-installer` artifact contains
`dist/release/Weaselware-0.1.1-windows-x64-Setup-unsigned.exe`, checksums and test
evidence. The frozen and installed application both collected real metrics
through Qt's native Windows platform with external Python/Qt removed from PATH.
Installation into a custom folder on the runner's D: drive, Unicode shortcut targets and uninstall passed. This is an unsigned
testing artifact; Windows 10/11 clean-machine and Application Control acceptance
remain release requirements.

For source runs, use `py -V:PythonCore/3.13 .\launch_windows.py`. It selects the
registered Python.org interpreter and a Windows-only environment in LOCALAPPDATA,
including when sources reside on a WSL UNC share. It checks ctypes/libffi and
unicodedata before dependency installation. A bare uv command from the share can
try to replace Linux `.venv`; `--no-sync` does not isolate it. `start.bat` delegates
to the launcher. No PowerShell execution-policy exception is needed.

## Packaging

`scripts/build.ps1` runs on Windows with Python.org Python 3.13, uv and the .NET 10 SDK. `scripts/build-hardware.ps1` builds the net472 LibreHardwareMonitor helper and checks its JSON protocol before copying it into the bundle. End users do not need the SDK. It preserves dependency metadata/licenses and the upstream LHM source archive; the generated NuGet lockfile records the native dependency resolution. It selects the exact interpreter, creates its standard-library venv under `%LOCALAPPDATA%\Weaselware\.venv-psf313`, and installs dependencies from `uv.lock`. `UV_PYTHON_PREFERENCE=only-system` is the only preference control; the conflicting `--no-managed-python` alias is not passed.

Normal source and installed launches never compile a sensor executable. An
explicit unsigned developer build exists for permitted development computers;
it is not a trusted end-user installation. Source autocompilation was removed
after a real Windows policy rejection. See [hardware setup](hardware-monitoring.md).
The Python package, module entry point, asset resources, build collection names and
logs all use `weaselware`.

The Python package also bundles direct Intel/AMD CPU, Nuvoton/ITE board and WDDM GPU
readers, plus pinned unmodified signed PawnIO modules with licenses/corresponding
source. They need no locally compiled bridge or external monitoring application.
The Sensors action explicitly installs the official signed driver through WinGet;
it does not run during normal startup or weaken Windows policy. Native access
can still require an administrator restart. These readers are also available in
source launches if the optional bridge is missing or blocked.

PyInstaller creates an application directory with no console window and no UPX compression. An Inno Setup installer embeds that directory. The installed files remain in a stable directory, so native-library signatures can be checked before release. Version resources and the manifest derive their version from `pyproject.toml` through `scripts/package_metadata.py`.
The root `LICENSE` (MIT for Weaselware's own code) and `THIRD-PARTY-NOTICES.txt`
are copied into the application directory and installed with it. Font, PawnIO,
Qt/Python package and native-helper licenses retain their original terms.

The installer:

- Shows **Select Destination Location**, including during upgrades. The default is `%LOCALAPPDATA%\Programs\Weaselware`; another folder writable by the current account can be selected. Installation uses normal user privileges.
- Creates Start and desktop shortcuts using the custom icon and stable `Weaselware.Monitor` taskbar identity.
- Offers to launch Weaselware at the end of interactive installation.
- Registers an uninstaller in Windows Settings → Apps.
- Detects an open Weaselware window through a named Windows mutex during installation and removal.

`scripts/ensure-inno.ps1` prepares Inno Setup on the **build machine** if it is missing. The fallback downloads a pinned official compiler installer and checks its Authenticode signature and publisher before running it. This helper never runs on an end user's computer.

## Local test build

With uv and Python.org Python 3.13 installed, run in the source directory:

```powershell
.\scripts\ensure-inno.ps1
.\scripts\build.ps1 -Installer -AllowUnsigned
```

If Python is installed at a known path, supply `-PythonExe "C:\path\to\python.exe"`. The interpreter must be Python 3.13. Run build scripts from a normal developer PowerShell session under the machine's existing execution policy.

Outputs:

| File | Purpose |
| --- | --- |
| `dist\release\Weaselware-0.1.1-windows-x64-Setup-unsigned.exe` | Unsigned test installer |
| `dist\release\SHA256SUMS.txt` | SHA-256 checksum of that installer |
| `dist\release\native-signatures.json` | Signature status, public signer and SHA-256 of every bundled EXE/DLL/PYD |
| `dist\Weaselware\Weaselware.exe` | Unpacked application; needs the rest of that directory |
| `build\bundle-check.json` | Required payload files, x64 PE architecture and pinned PawnIO integrity |
| `build\frozen-smoke.png` | Native Windows window from the frozen application's live-metrics test |
| `build\frozen-smoke.json` | Qt platform, Windows version, elevation status, executable/screenshot hashes and startup result |

The version in output filenames follows `pyproject.toml`.

Before launch, `scripts/check_windows_bundle.py` checks the Python runtime,
ctypes/libffi, psutil, Qt Windows platform plugin, VC runtime DLLs, helper,
mascot, Inter, licenses and corresponding PawnIO source. Required native
components must be x64 PE images, and the original PawnIO modules must match
their pinned SHA-256 values. This is a payload audit, not a signature check
or proof that DLL loading succeeds.

The build then invokes the frozen executable with Python/Qt developer environment
variables cleared and only Windows directories on `PATH`. It uses Qt's native
`windows` platform even when the calling CI job sets `QT_QPA_PLATFORM=offscreen`.
It requires an actual collected sample, successful exit and a PNG screenshot.
The evidence records which platform ran and whether the test had administrator
rights. `-Platform offscreen` remains available for diagnostics; its result must
not be represented as a native Windows-window test.

In a clean Windows VM, also run:

```powershell
.\scripts\test-windows-installer.ps1 -InstallerPath .\dist\release\Weaselware-0.1.1-windows-x64-Setup-unsigned.exe -OutputPath .\build\installer-test
```

This verifies silent install into a custom path containing spaces and Unicode, bundled
license files, shortcut targets, live-metrics startup of the installed app and
removal. It uses `RUNNER_TEMP` when available (a different drive from the default application folder on the hosted runner), otherwise the Windows temporary directory. It refuses to run over an existing Weaselware installation or shortcuts.
Install/uninstall logs, the installed application's screenshot/startup evidence
and signature report are saved to the output directory. This is a functional
packaging test; it does not simulate Smart App Control or establish SmartScreen
reputation. A hosted build runner also contains runtimes and tools that a new
user's PC may lack.

Before publishing, check the exact signed download on clean Windows 10 and
Windows 11 x64 machines as a standard user, without Python, uv, Qt or developer
tools installed. Download through a browser so the normal downloaded-file trust
checks apply. Confirm installation, launch from both shortcuts, live basic
metrics, minimize/restore and uninstall. Keep optional sensor-driver setup a
separate explicit action. Verify a Windows 11 installation with Smart App Control
enabled and retain the actual outcome; do not treat CI or hashes as a substitute.

## Signing and Windows trust

Bundling removes end-user Python installation and uv setup. It does not by itself resolve Windows Application Control. Microsoft's [Smart App Control guidance](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/smart-app-control/) describes checking executable code, including libraries. Signing only the outer setup executable leaves blocked DLLs or PYDs unresolved.

The supported signing path uses an existing trusted code-signing certificate in `Cert:\CurrentUser\My` with an accessible private key and the Code Signing EKU. Install SignTool from the Windows SDK on the build machine, then run:

```powershell
.\scripts\build.ps1 -Installer -CertificateThumbprint "YOUR_CERTIFICATE_THUMBPRINT"
```

The build:

1. Preserves native files whose Authenticode signatures already validate.
2. Signs unsigned EXE, DLL and PYD files with SHA-256 and an RFC 3161 timestamp.
3. Rejects invalid or untrusted existing signatures and generates a full signature report.
4. Uses Inno Setup's compiler signing integration for Setup, the uninstaller and temporary setup copies. Signing just the final setup executable is insufficient; see [Inno Setup SignTool](https://jrsoftware.org/ishelp/topic_setup_signtool.htm).
5. Verifies the final installer with SignTool and produces its checksum.

The signed filename has no `-unsigned` suffix. For a signed installer, add `-RequireTrusted` to the clean-VM installer test to require valid signatures on all installed native files, including the uninstaller.

This path needs a real trusted certificate. A self-signed certificate does not establish public trust. Modern hardware or cloud-backed certificates may require their provider's signing agent instead of a portable PFX; that integration is not configured here. Microsoft Artifact Signing is also not configured. See [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) for the signing and verification contracts.

A valid signature does not guarantee that a new download will avoid every warning: [SmartScreen reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) and organizational allowlists are separate controls. Microsoft Store distribution is a possible future route; no Store package or submission is implemented. The project does not disable Windows security, add exclusions or alter execution policies.

## GitHub Actions

Upload the project to the configured repository, including `.github/workflows`.
Keep `.venv`, `build`, `dist`, credentials and signing keys out of the repository.
Build and test workflows do not publish public releases. The dedicated release
workflow below publishes only the pinned installer after verifying its evidence.

### Public release

The **Publish Windows release** workflow publishes the pinned, previously tested
artifact as the regular Latest release `v0.1.1`. It runs manually or when its own workflow file
changes on `main`. It validates the original successful run, archive digest,
bundle/startup evidence, installer checksum and uploaded asset digests before
publishing. Retries reuse an existing release without replacing its files or
moving its tag. The version tag points to the publishing commit; an explicit
comparison permits only release notes and the publisher workflow to differ from
the tested source, so the application matches the verified build. For another
version, update the artifact/source pins, tag and release notes after its
installer test passes. The signed release workflow
continues to require the release certificate.

The earlier `v0.1.0-preview.1` release remains available so existing preview
download links continue to work. A regular release label does not sign its files.

### Unsigned test builds

No signing secrets are needed:

1. Open Actions → **Windows installer** → **Run workflow**.
2. Leave `signed` and `draft_release` disabled.
3. Download the `Weaselware-windows-<version>` artifact after a successful run.
4. Extract it and use the explicitly named `Setup-unsigned.exe` for testing.

The `Validate and build` workflow also builds and tests the installer on Windows for pushes and pull requests. Its installer artifact is named `Weaselware-windows-test-installer`.

### Signed release

For a provider that permits an exportable PFX, configure a protected GitHub environment called `windows-signing` with:

| Secret | Content |
| --- | --- |
| `WINDOWS_SIGNING_PFX` | Base64-encoded trusted code-signing PFX with private key |
| `WINDOWS_SIGNING_PASSWORD` | Password for the PFX |

Restrict this environment to trusted release refs and configure any required reviewers in GitHub. Do not commit the PFX or its password. The workflow imports the key into the ephemeral runner's current-user certificate store, removes its temporary PFX, and removes the imported key after the job. Certificate/key export must be permitted by the signing provider; a cloud or hardware service requires a different import/signing step.

Run the workflow with `signed` enabled to build and verify a signed installer. With `draft_release` also enabled, select an existing tag matching `v<project.version>` (currently `v0.1.1`). This creates a **draft** release with the installer, signature report and checksums. Public publishing remains a separate review action.

Verification artifacts contain installation/removal logs and screenshots. Test the final download on clean supported Windows versions before publishing; CI success alone does not prove acceptance under each user's Windows security policy.
