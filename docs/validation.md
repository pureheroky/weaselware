# Validation

Updated on 10 December 2026 in the Linux/WSL workspace using Python 3.13, PySide6 6.12.1 and psutil 7.2.2. The project environment and lockfile are managed by uv.

| Check | Result |
| --- | --- |
| Unit, collector-double, packaging and GUI interaction tests | 243 passed; 4 skipped (native Windows PDH, mutex, CIM/events and storage health integration) |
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
| Multi-image Windows ICO | All 9 sizes decoded through Qt's ICO reader |
| Weasel SVG and high DPI rendering | Rendered at small sizes and 2× scaling; PNG/SVG/ICO exports produced |
| Bundled Inter | Actual font engine family checked on headings, search and chart font; no system Inter installed in this environment |
| Tray interactions | Hide/restore, Pause/Resume, live tooltip while paused and explicit Quit from a hidden window verified through Qt actions |
| System-tray availability | Checked in application logic; the offscreen Linux test backend has no native tray, so Windows notification-area placement remains unverified |
| Python wheel / source distribution | Rebuilt after renaming; inspected archive entries and GUI entry point. The `weaselware` package, SVG/ICO, bundled Inter and shared C# bridge source are included. The source distribution also contains the native project linking that source. |
| PyInstaller bundle on Linux | Rebuilt with the isolated collector; launched from `/tmp` with developer Python/Qt removed from `PATH`, spawned its collector, received real samples and saved a PNG. Exited cleanly with an empty error log. This is an offscreen Linux packaging check, not a Windows executable or a Linux desktop distribution test. |
| Minimal interface and standard cursor behavior | Verified; decorative badges, status text and clock removed; buttons and cards use the system arrow and text fields retain the system text cursor |
| Custom control symbols and Preferences | Rendered and inspected; search clearing, combo keyboard selection, checkbox toggling and collapsible metric definitions verified |
| Custom dropdown popup | Explicit QListView and painted delegate verified; Down/Enter selects the correct sampling interval. Popup screenshot inspected with custom checkmark and red selection. |
| Weaselware branding | UI, command/distribution, app identity, installer, executable version resources and generated wordmark renamed. Window/native reader/build use the bundled nine-size ICO; the tray renders the same SVG with transparency. Duplicate exports removed. |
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
| Windows sensor helper | C# 5 bridge shared by the SDK release build and explicit unsigned developer build; Windows CI is configured to check build/protocol output. These jobs have not run remotely. The user reported error 4551 from the former automatic preparation path. Real CPU/GPU/board/PawnIO access and a trusted signed release remain unverified. |
| Native Windows inventory and event logs | Integration test provided; not executed on Linux. No claim is made that the native queries have passed on Windows. |
| Collection error visibility | Verified across navigation, pause/resume and recovery after a successful sample |
| Native Windows PDH counters | Not run on Linux; Windows-only integration test provided |
| Windows package metadata | Tested version validation, EXE version resource syntax and manifest generation; version changes preserve normal-user privileges and DPI awareness |
| Windows taskbar identity and installer mutex | Mocked Windows API lifecycle passed; actual named-mutex lifetime test requires Windows |
| Smoke-test failure detection | Verified in a separate Qt process: no collected samples returns exit code 1 |
| uv Python preference conflict | Actual uv invocation with `UV_PYTHON_PREFERENCE=only-system`, automatic downloads disabled and an explicit system interpreter passed; the redundant `--no-managed-python` flag was removed |
| Windows source launcher and WSL isolation | 13 tests cover PythonCore registry selection, fresh-session settings, LOCALAPPDATA isolation, ctypes/libffi preflight, preserved Linux `.venv`, UNC paths/spaces, existing/incompatible environments, setup failure and application exit codes. Calls to Windows interpreters/registry use explicit doubles; native Windows launch remains unverified. `start.bat` delegates to this launcher. A Windows CI source-launch smoke check is provided, using the runner's interpreter with only registry selection substituted. |
| Reported libffi block and recovery | Read-only PE inspection found no embedded signature table in the user's uv-managed libffi-8.dll; the installed Python.org copy includes a Python Software Foundation certificate. Windows trust/Authenticode verification was not run. The damaged Linux environment was restored from cached locked dependencies, the 190-test suite passed, and the demo GUI launched with a screenshot and empty error log. |
| Workflow YAML | Both files parsed successfully; workflows have not been run on GitHub |
| Windows `.exe` and Inno Setup installer | Not built on Linux; scripts and Windows jobs provide frozen-app, install, shortcut, uninstall and signature checks |
| Windows payload audit | Six additional tests cover complete fixture payloads, missing Qt/VC runtime files, x86/truncated PE rejection, pinned-module changes, missing corresponding source and CLI failure reports. A few actual installed Windows Python/Qt PE headers were read successfully. This does not execute Windows code or validate a real frozen Windows bundle. |
| Native package/installer test preparation | Frozen and installed app checks now default to the native Qt `windows` platform, clear external Qt/Python paths and record OS, elevation, platform, executable/screenshot hashes and real-sample startup evidence. Installer tests use spaces/Unicode in the destination and check license deployment. These PowerShell tests have not run here. |
| Windows Application Control setup | Source launch/build explicitly selects PythonCore 3.13 and a new standard-library venv. The packaged distribution bundles the runtime and supports native-library/installer/uninstaller signing. PowerShell scripts have been reviewed but cannot be executed in this Linux sandbox; recovery on the affected Windows machine and signed release validation remain unverified. |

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

The Windows job is configured to run native PDH/mutex tests, build an unsigned
installer, launch the bundled application through Qt's native Windows platform
without developer Python/Qt on `PATH`, install it into a fresh temporary
directory, validate shortcuts and remove it. A separate manual workflow supports
signed builds and draft releases. These Windows checks are provided, not reported
as passed. The first GitHub validation run is pending; no signing
certificate or published signed installer is available. Read-only Windows interop also
failed with `UtilBindVsockAnyPort: socket failed 1`, preventing native execution
from this WSL environment. See [Windows distribution](windows-distribution.md).
