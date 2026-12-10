# Validation

Updated on 10 December 2026 using the Linux/WSL workspace and GitHub Actions on Windows Server 2025 x64 (10.0.26100). Python 3.13, PySide6 6.12.1 and psutil 7.2.2 are managed by uv. The [verified build](https://github.com/pureheroky/weaselware/actions/runs/48632390228) tested commit `a2e4ac43e7da4096445f64b1f1240d1f60420bbb9d45bf014ba4ce925c9338a1`.

| Check | Result |
| --- | --- |
| Unit, collector-double, packaging and GUI interaction tests | 251 tests per platform: Windows 249 passed / 2 POSIX-only skipped; Linux 245 passed / 6 Windows-only skipped. Windows includes native PDH, mutex, CIM/events, storage-health integration and Inno signing-mode validation. |
| Ruff lint | Passed |
| Startup page | Independent reader messages update the checklist before a slow first metric snapshot. Pipe writes are serialized across sampler/reader threads; terminal statuses do not regress. A finished checklist requests a fresh snapshot immediately, and the dashboard still waits for actual data and the completion animation. Tested blocked sampling, separate inventory/event completion, sensor success/unavailability, stale snapshots, retry, partial opening and shutdown. Actual Qt views inspected at 1120×760 and 1460×960, with expanded long errors and scaling. See [startup](startup.png). |
| Live text selection | Tested unchanged errors during chart updates, keyboard copying, changed values/prefixes, reverse selection, UTF-16 offsets, Windows CRLF/nonbreaking spaces and inventory field reuse. Read-only text retains no undo history. Collection remains live while text is selected. |
| Native storage discovery fallback | QueryDosDevice enumeration/growing buffers, descriptor bus/string bounds, read-only metadata handles, per-device failures and SMART fallback after a restricted query tested with explicit API doubles. Original stderr/exit/path diagnostics are retained, and failed executables are not launched again. Real Windows discovery/SMART reads remain unverified here. See [labelled demo fallback](smart-fallback.png). |
| Ruff formatting | Passed |
| MIT license and product README | Root MIT license, package SPDX metadata, license texts in wheel/source, preserved Inter/PawnIO notices and Windows bundle copy steps verified. README now contains product features, source launch, usage and essential reading limitations. |
| Lockfile consistency, `uv lock --check --offline` | Passed |
| Real OS metrics collector | Passed |
| GUI smoke test with real metrics | Passed; closed cleanly with no logged errors |
| GUI smoke test in demo mode | Passed; screenshot captured |
| Visual inspection at 1460×960 and 1120×760 | Passed; content scrolls at the smaller size |
| Physical-disk diagnostics view | Rendered and visually inspected at 1460×1080 with labelled demo metrics |
| Windows ICO generation through Qt | Passed |
| Multi-image Windows ICO | All 9 transparent sizes decoded through Qt's ICO reader. Native Windows `LoadImageW` / `DrawIconEx` compositing preserved light and dark backgrounds outside the mascot at all nine sizes. |
| Weasel SVG and high DPI rendering | Rendered at small sizes and 2× scaling; PNG/SVG/ICO exports produced |
| Bundled Inter | Actual font engine family checked on headings, search and chart font; no system Inter installed in this environment |
| Tray interactions | Hide/restore, Pause/Resume, live tooltip while paused and explicit Quit from a hidden window verified through Qt actions |
| System-tray availability | Checked in application logic; the offscreen Linux test backend has no native tray, so Windows notification-area placement remains unverified |
| Python wheel / source distribution | Rebuilt after renaming; inspected archive entries and GUI entry point. The `weaselware` package, SVG/ICO, bundled Inter and shared C# bridge source are included. The source distribution also contains the native project linking that source. |
| PyInstaller bundle on Linux | Rebuilt with the isolated collector; launched from `/tmp` with developer Python/Qt removed from `PATH`, spawned its collector, received real samples and saved a PNG. Exited cleanly with an empty error log. This is an offscreen Linux packaging check, not a Windows executable or a Linux desktop distribution test. |
| Minimal interface and standard cursor behavior | Verified; decorative badges, status text and clock removed; buttons and cards use the system arrow and text fields retain the system text cursor |
| Custom control symbols and Preferences | Rendered and inspected; search clearing, combo keyboard selection, checkbox toggling and collapsible metric definitions verified |
| Custom dropdown popup | Explicit QListView and painted delegate verified; Down/Enter selects the correct sampling interval. Popup screenshot inspected with custom checkmark and red selection. |
| Weaselware branding | UI, command/distribution, app identity, installer, executable version resources and generated wordmark renamed. Window, taskbar, tray and executable resources use the same transparent nine-size ICO. The previously baked-in dark tile was removed from the ICO and PNG/SVG exports. Actual Qt icon previews were inspected on light and dark surfaces at 16–48 px, alongside expanded long Health details at 1120×760 and 1460×960. Duplicate exports removed. |
| Process-table update performance | Same offscreen cProfile workload: 600 synthetic processes, 20 overview updates. Data preparation/render dispatch dropped from 45 ms to 1.5 ms per update; total including event processing/painting from 54 ms to 9 ms. These Linux measurements are not a Windows performance guarantee. |
| Chart hover performance | Current full-app cached pointer repaint mean 0.20 ms on 3600 samples. Live-sample/resize invalidation, original tooltip values, extrema and gaps tested; see [performance](performance.md). |
| Whole-application performance and cleanup | Current 3600-sample / 600-process workload: overview 40.1→30.6 ms, disk 67.1→51.8 ms; first-window construction/show 511.7→134.0 ms. Native Linux collection process-tree peak RSS 151.3→139.6 MiB, visible CPU approximately unchanged at 2.21% of one core. See [method and raw results](performance.md). Tests cover on-demand page reuse, continued hidden/minimized collection and latest-data restore, history cache expiry, deleted Preferences dialogs, interval changes during spawn and shared worker shutdown. No native Windows performance run was available. |
| Isolated collection | Spawned real OS collector, live interval command, latest-sample handoff and forced shutdown of a hung collector tested on Linux |
| System inventory | Tested CIM normalization, multi-CPU/memory/storage values, unknown properties, repeated refresh, timeouts, preserved errors and access without blocking on the background query |
| Health | Tested provider-qualified event guidance, unknown IDs, past events versus current load, low-space and single-core conditions, journal deduplication, navigation, retained event selection and explicit read-error state |
| New System / Health interface | Rendered with labelled demo inventory/events and visually inspected at 1460×1080; all pages render in the Qt interaction suite |
| Flat sections and expanded event details | Qt interaction suite includes 34 tests. Reviewed all 10 pages for nested bordered panels: none found. Actual offscreen captures at 1120×760 and 1460×1080, with 100%, 150% and 200% scaling. Checked short/long plain-text messages, wrapping unbroken identifiers, keyboard copying, page scrolling, retained event selection/disclosure state and flat SMART metrics. The latest driver-unavailable/SMART-unsupported views were inspected at 1460×960 and 1120×760, including 150% scaling, expanded long technical details and recovery. See [event details](event-details.png), [policy notice](sensor-policy-block.png), [SMART](smart.png) and [design rules](interface-design.md). |
| Developer sensor build and policy rejection | Automatic source builds were removed after the user's Windows machine returned error 4551. The developer build now requires explicit `--build`. Tests verify that normal collection never invokes preparation, policy errors retain the attempted executable and stop retries, and independent GPU fallback remains live. Checksum, extraction, timeout, cancellation, protocol and cache tests still cover the opt-in build. These checks use explicit doubles; the trust block has not been resolved by a signed release. |
| NVIDIA fallback | Tested multiple cards, stable identifiers, quoted names, VRAM units, missing/invalid values, fan percentage, protected installation path selection, read-only arguments, timeout termination and no retries after a policy block. No physical NVIDIA card or real Windows driver was tested here. |
| Direct CPU / board sensors | Pinned bundled module hashes, load/read packets, short-output rejection, resource cleanup and shared mutex handling tested. Intel DTS validity/TjMax, AMD offsets, physical-core/socket/group topology, affinity restoration and RAPL energy wrap/gaps tested. Nuvoton fan/register math, logical-device/bank/lock restoration, ITE bank restrictions and unassigned-input semantics tested. Explicit API doubles; real PawnIO access remains unverified. |
| WDDM GPU reader | Fixed-width Windows structures, UTF-16 names, multiple adapters, stable LUID keys, temperature/clock/percentage units, zero-filled replies, stopped fans and handle cleanup tested with API doubles. No external monitoring application is required. |
| Driver setup | Official pinned WinGet command and missing-App-Installer fallback tested. UI requires an explicit action, disallows demo/repeated starts, keeps telemetry live, shows setup failure/reboot states and defers window closing until setup finishes. No kernel driver was installed here. |
| SMART transport and unavailable states | SATA bypasses NVMe queries; ATA command allowlist, native ABI, header-only input, buffer/completion validation, NVMe adapter-scope fallback, access-denied handling and unknown status tested. Reported WMI failure cannot be erased by native status. Unsupported access is distinct from hardware failure; original diagnostics remain in a flat disclosure. SAT/SCSI/vendor RAID transports remain unsupported. |
| New resources in packages | Wheel and source distribution rebuilt; module hashes, LGPL/MPL licenses, corresponding module/include sources and GUI entry point inspected. A separate Linux PyInstaller resource probe launched from /tmp without developer Python on PATH and verified all three modules/licenses/sources. This does not validate the Windows executable, runtime driver signature checks or physical sensors. |
| Python package rename | Package, imports, entry points, resource lookups, logs, test patches, scripts, signing environment variables and documentation use `weaselware`. Old source package removed; editable installation refreshed with uv. The installed GUI command passed a demo smoke test. A rebuilt Linux PyInstaller bundle launched from `/tmp` without developer Python/Qt on `PATH`, collected real OS samples, rendered Sensors and exited cleanly with an empty `weaselware.log`. This does not verify the Windows executable or sensor reader. |
| Hardware sensors and SMART | Decoder fixtures, read-only NVMe request layout, descriptor bounds, 128-bit counters, ATA thresholds/PNP mapping, missing/inactive status, helper UTF-8 pipe, stale alerts, live UI rows, selected drive and history metadata reuse tested |
| Windows sensor helper | Both the explicit C# 5 developer build and SDK net472 build passed on the Windows runner, including helper self-test/protocol output. Real CPU/GPU/board/PawnIO access and a trusted signed release remain unverified; the hosted VM does not establish physical-device support. |
| Native Windows inventory and event logs | Native CIM and event-query integration passed on the hosted Windows runner. Physical-machine coverage is still required. |
| Collection error visibility | Verified across navigation, pause/resume and recovery after a successful sample |
| Native Windows PDH counters | Passed on the hosted Windows runner. |
| Windows package metadata | Tested version validation, EXE version resource syntax and manifest generation; version changes preserve normal-user privileges and DPI awareness |
| Windows taskbar identity and installer mutex | Mocked API lifecycle and actual Windows named-mutex lifetime test passed. Native taskbar appearance was not visually inspected. |
| Smoke-test failure detection | Verified in a separate Qt process: no collected samples returns exit code 1 |
| uv Python preference conflict | Actual uv invocation with `UV_PYTHON_PREFERENCE=only-system`, automatic downloads disabled and an explicit system interpreter passed; the redundant `--no-managed-python` flag was removed |
| Windows source launcher and WSL isolation | 13 unit tests passed. The native Windows source-launch smoke check passed with the runner interpreter; only registry selection was substituted. It preserved the project-environment sentinel. A real Windows-to-WSL UNC launch and the affected user PC remain unverified. |
| Reported libffi block and recovery | Read-only PE inspection found no embedded signature table in the user's uv-managed libffi-8.dll; the installed Python.org copy includes a Python Software Foundation certificate. Windows trust/Authenticode verification was not run. The damaged Linux environment was restored from cached locked dependencies, the 190-test suite passed, and the demo GUI launched with a screenshot and empty error log. |
| Workflow YAML | All workflow files parsed successfully. Validate and build passed on Windows and Linux; checkout supports the repository SHA-256 object format. The manual signed-release workflow has not been exercised with a real certificate. |
| Windows `.exe` and Inno Setup installer | Unsigned x64 executable and setup built successfully. Frozen and installed apps launched through native Qt windows, collected real metrics with external Python/Qt removed from PATH, and exited successfully. Installation into a custom Unicode/space path on the runner's D: drive, license deployment, Start/desktop shortcut targets, registration and uninstall passed. The destination page is enabled for interactive installation and upgrades. No trusted signed release exists. |
| Public installer download | [0.1.1](https://github.com/pureheroky/weaselware/releases/tag/v0.1.1) is a regular Latest release using the exact tested artifact. Archive, installer and uploaded asset SHA-256 values were checked before publication. An anonymous download through the Latest URL passed a byte comparison. The tag points to the release commit, whose application files are checked against the tested source; only release notes and the publisher workflow may differ. Publication and an anonymous byte-for-byte download check passed in [the release workflow](https://github.com/pureheroky/weaselware/actions/runs/48634460342). The public EXE is unsigned. |
| README presentation | Added a charcoal/red header and functional download graphic using the existing mascot and bundled Inter outlines. SVGs are self-contained and were rendered and visually inspected. README links/images resolve locally and its download targets the published Latest installer; example screenshots remain labelled as demo data. Installation steps cover folder selection, and a collapsed Windows 11 section documents the optional manual Smart App Control change with its system-wide effects and Microsoft guidance. No application or installer code changes Windows security settings. |
| Windows payload audit | Required Python, Qt, psutil, VC runtime, helper, branding, Inter and license/source files passed the real x64 bundle audit; pinned PawnIO module hashes matched. Six fixture/CLI tests also passed. Payload checks do not establish signature trust. |
| Native package/installer test preparation | PowerShell package and installer checks passed on Windows. Evidence records native Qt platform, OS, elevation status, executable/screenshot hashes and actual sample startup. Windows Shell correctly reads Unicode shortcut targets; legacy WScript.Shell was removed from the test. Screenshots, logs and reports are included in the test artifact. |
| Windows Application Control setup | Runtime bundling and unsigned install/start/uninstall passed on a hosted Windows runner. A real signing certificate, clean Windows 10/11 standard-user tests and Smart App Control acceptance remain unverified. These tests do not resolve the reported policy block on the user PC. |

Tests cover elapsed-time rates, invalid counters and resets, CPU normalization, process creation and PID reuse, partial access denial, disappearing processes, PDH value conversion, evidence-based diagnostics, history retention, event deduplication, atomic exports, literal process search, numeric sorting, persistent selection, pause/resume, process details, every GUI page, release metadata and taskbar/mutex integration.

The system collector tests use real Linux OS counters. The isolated process-sampling tests use an explicit OS double. GUI tests render actual Qt widgets with `QT_QPA_PLATFORM=offscreen`; they are not browser mockups. A benign `propagateSizeHints` warning from the offscreen Qt platform occurred when opening a process dialog.

Updated screenshots: [overview](overview.png), [disk diagnostics](disk-diagnostics.png), [Preferences](preferences.png). The compact overview was also inspected at 1120×760. Metric definitions are collapsed by default; live capacity, page file usage and adapter rates remain visible.

Brand preview: [weasel and wordmark](branding.png). The icon uses the user's supplied front-facing reference. The Inter font is bundled unchanged with its original license; the wordmark is exported as vector outlines.

Reproduce the full suite after installing dependencies:

```powershell
uv sync --locked --group dev
uv run ruff check .
uv run ruff format --check .
uv run python -m unittest discover -s tests -v
uv run weaselware --demo --smoke-test --screenshot artifacts/overview.png
```

The linked Windows run passed native integration tests, the explicit developer
reader build, SDK helper build, bundle audit, native frozen-app startup and the
full installer/uninstaller test. The test artifact contains the unsigned setup,
checksums, signature report, screenshots, shortcut diagnostics and installation
logs. No security policy was changed and no driver was installed.

This hosted Windows Server runner is not a clean Windows 10/11 consumer machine.
The signed release, Smart App Control acceptance, actual hardware sensor access
and standard-user clean-machine checks remain outstanding. Local WSL interop
still cannot execute Windows programs; native evidence comes from GitHub Actions.
See [Windows distribution](windows-distribution.md).
