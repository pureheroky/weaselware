# Sensors and SMART

Weaselware reads hardware itself. HWiNFO and other monitoring applications are not
required. Source launches include direct Python readers, bundled signed PawnIO
modules, Windows WDDM telemetry and an independent NVIDIA-driver reader. No sensor
EXE or DLL is downloaded or compiled during launch. Windows releases can also
bundle the LibreHardwareMonitor bridge for additional device support.

Every reading identifies its source. Unavailable values remain `—`; demo data is
explicitly labelled.

## First use on Windows

1. Open **Sensors → Install sensor driver**. This explicitly runs Windows App
   Installer for the official signed `namazso.PawnIO` package, pinned to 2.2.0.
   Complete the normal Windows administrator prompt. Monitoring continues during
   setup. If WinGet is unavailable, the action opens [PawnIO's official site](https://pawnio.eu/).
2. Select **Restart as administrator** after installation finishes. Protected
   CPU/board registers and ATA pass-through commonly require these rights.
3. Restart Windows if the installer requests it. Otherwise sensor collection
   retries access on the next refresh without rebuilding anything.

Driver installation is an explicit user action; normal launches never install a
kernel driver. The official signed edition is used. The unrestricted edition,
Defender exclusions and policy changes are not required or offered.

The original error 4551 affected a locally compiled helper. The direct readers
avoid that helper when it is missing or blocked. A blocked optional executable is
not retried during the same session, and its original reason stays visible.
Elevation does not override Application Control on an executable, Python extension
or driver. Organizational policies can still require administrator approval.
There is currently no published signed Weaselware installer.

## Reader coverage

Selection uses processor family, detected chip and storage bus, rather than a
particular computer model. Availability also depends on firmware, the Windows
driver, permissions and the device exposing a reading.

| Source | Readings and limits |
| --- | --- |
| Intel family 6 / PawnIO | Valid digital temperatures for physical cores and CPU packages, with TjMax read from the processor. Package power from RAPL energy deltas when available. No invented 100 °C limit. Processor groups, multiple packages and SMT topology are handled. |
| AMD Zen, families 17h–1Ah / PawnIO | Die temperature from SMN and package power where exposed. Documented Tctl offsets are removed for affected older Ryzen/Threadripper models. Direct die temperature currently covers the first CPU package. |
| Windows WDDM | Driver-reported GPU temperature, memory clock, main fan RPM and power percentage on NVIDIA/AMD/Intel drivers that implement the queries. Power percentage is not watts. Zero-filled unsupported replies create no readings. |
| Installed NVIDIA driver | Independent read-only `nvidia-smi` query for temperature, load, memory, watts, clocks and fan duty where supported. Fan duty is a percentage, not RPM. No utility is downloaded. |
| Nuvoton / ITE Super I/O | Detected NCT6779/NCT679x and selected IT86/87-family monitors: configured thermal inputs, active fan headers and unscaled voltage inputs. Unknown chips remain unsupported. No guessed CPU-fan connector or 12 V/5 V rail labels. |
| Windows reliability | Drive temperature, endurance used, power-on hours and uncorrected read/write counts, when the storage driver exposes them. |

Unassigned motherboard thermal inputs use a separate `temperatureinput` kind:
their values can be inspected and graphed, but do not produce CPU maxima or
overheating claims. Floating inputs can look plausible. Voltage inputs retain the
chip's ADC scale; motherboard resistor-divider ratios are not guessed. A fan
header appears after rotation is observed, then retains a real zero when stopped.
RAM, VRM, embedded-controller and battery-wear sensors are not universally exposed;
unsupported readings are not fabricated.

Direct CPU/board access uses only monitoring operations. Shared PCI/ISA mutexes
coordinate access with other readers. Thread affinity, Super I/O logical device,
register bank and temporary monitor-space access are restored in `finally` blocks.
Weaselware exposes no fan/PWM, clock, voltage or firmware controls.

Signed modules are bundled unchanged from LibreHardwareMonitor v0.9.6, originating
from [PawnIO.Modules 0.1.6](https://github.com/namazso/PawnIO.Modules/tree/0.1.6).
SHA-256 pins check their integrity; the official driver checks their signatures.
The LGPL license and corresponding module/include sources are packaged under
`assets/hardware/pawnio`. The board register maps retain LibreHardwareMonitor's
MPL-2.0 attribution and license. These are not additional PyPI dependencies.

The optional pinned LibreHardwareMonitor 0.9.6 bridge supplies additional sensors
in Windows builds. Existing Libre/Open Hardware Monitor WMI providers and Windows
ACPI zones are compatibility sources, not dependencies. An ACPI zone is explicitly
labelled and never substituted for CPU package temperature. Healthy direct CPU
readings skip PowerShell sensor queries. Linux temperatures use psutil/OS sensors.

Failures appear in a red notice with selectable details; preparation and partial
readings use amber. Empty sensor graphs/selectors are hidden until readings arrive,
then return automatically. Driver and administrator actions sit near sensor status
on Windows. Storage failures have their own notice and do not hide working sensors.
See the [actual Qt unavailable-state capture with labelled demo data](sensor-errors.png).
The [policy-block capture](sensor-policy-block.png) shows an unavailable CPU reader
alongside independent illustrative NVIDIA readings, all explicitly labelled as demo data.

Native sensor polling is approximately every 2 seconds; compatibility polling is about every 5 seconds to avoid repeatedly starting PowerShell at high frequency. Neither blocks the GUI or the main CPU/RAM/process sampler. New frames update the UI immediately. The selected-sensor graph uses original measurement times, reuses the rendered image for pointer movement and retains gaps after long interruptions. Repeated OS samples share sensor metadata in history. Temperature margins (such as Distance to TjMax) and explicit temperature limits are separate kinds, excluded from current-temperature maxima and heat alerts. Signed voltage/power graphs include negative values instead of clamping them to zero. Fan zero RPM is valid; missing, nonfinite or invalid temperatures are not turned into zero. Signed voltage/power readings are retained.

The top temperature cards are maxima of returned CPU/GPU/drive readings, not necessarily CPU package/GPU core values. GPU hotspot and memory sensors have different limits. Select the exact sensor to inspect it. A generic high-temperature observation is a prompt to compare the model's limit, not a diagnosis of a cooling failure. Reported critical limits are used only when supplied by the source.

Battery status uses psutil's OS battery data: charge, AC connection and estimated remaining time. No battery is shown as **Not detected**, and an unknown time is not rendered as zero. Battery wear/cycle estimates are not inferred from charge percentage.

## Drive health

All storage operations are read-only. The application does not enable SMART, run self-tests, reset counters, change drive settings, or update firmware.

If the Windows PowerShell/CIM query fails, native `QueryDosDeviceW` discovery and
`STORAGE_DEVICE_DESCRIPTOR` reads supply physical indices, model, serial and bus
type. SMART reads then proceed through the existing ATA/NVMe transports. Missing
Windows reliability counters produce a partial-data notice; useful device readings
remain available. Original PowerShell stderr, exit code and query path are retained
in Technical details. If both discovery methods fail, previous results are marked
stale and the full diagnostics remain copyable even without a drive record.
An executable blocked by policy is not launched repeatedly. Compatibility scripts
use ordinary PowerShell arrays rather than constructing generic .NET lists. No
execution-policy or language-mode setting is changed.
See the [labelled Qt fallback preview](smart-fallback.png). Native enumeration and
descriptor formats follow [QueryDosDeviceW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-querydosdevicew)
and [STORAGE_DEVICE_DESCRIPTOR](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddstor/ns-ntddstor-_storage_device_descriptor).

- **NVMe:** device-scope queries fall back to adapter scope for unsupported requests. Windows `IOCTL_STORAGE_QUERY_PROPERTY` reads the standard 512-byte SMART/health log. The code validates protocol and buffer bounds and opens the device without write access. It decodes critical warning bits, composite temperature, available spare, reported endurance used, power-on hours, media/data errors, unsafe shutdowns and data read/written. Counters retain full 128-bit precision. See [Microsoft's NVMe query documentation](https://learn.microsoft.com/en-us/windows/win32/fileio/working-with-nvme-devices).
- **ATA/SATA:** matched WMI data is supplemented with native ATA pass-through when the raw table is absent. Only SMART Read Data, Read Thresholds and Return Status commands are allowed. Windows requires a read/write-access handle for this IOCTL; no data-out commands are sent. Known SATA drives never receive NVMe queries. Unknown overall-status signatures are not a pass, and a failure from either source is retained. Matching uses the drive's PNP identity, never array order or a fuzzy model name. Threshold failures require a reported nonzero threshold and pre-failure attribute flag. Raw fields are vendor-specific: the application does not guess drive temperature or lifetime from a raw attribute byte.
- **Windows reliability counters:** when exposed, temperature, wear, power-on hours and uncorrected read/write counts supplement the drive record. They are labelled separately and do not manufacture a SMART pass. Microsoft documents [these counters and units](https://learn.microsoft.com/en-us/windows-hardware/drivers/storage/msft-storagereliabilitycounter).

`Incorrect function` (WinError 1) identifies an unsupported query, not a drive
failure verdict. An amber explanation retains useful Windows readings; access
denied offers an administrator restart. I/O errors, policy rejection and an actual
SMART failure have distinct messages. Original per-method errors remain selectable
under the flat **Technical details** disclosure. SAT/SCSI pass-through and vendor
RAID transports are not implemented.

Storage is polled approximately once per minute in its own background thread. Some USB bridges, RAID controllers, virtual disks and drivers hide SMART; access may require elevation. Such drives show **Not reported**, with a reason, instead of **Passed**. A failed refresh retains previous records and marks them stale. A passed SMART status is not a guarantee of future reliability. NVMe endurance used is a manufacturer estimate, can exceed 100%, and does not predict remaining days. Lifetime media/unsafe-shutdown counters are not evidence of a new error in the current interval.

Health adds actionable observations for fresh reported SMART warnings, endurance estimates at/above 100%, recorded media/data errors, high/critical temperatures and low battery. Stale hardware readings do not become current alerts. The existing Event journal records the start of these conditions. Full JSON export includes current drive health/attributes and sensor history; raw SMART tables are not duplicated on every history sample.

## Source launch

From Windows, use the source launcher so WSL's Linux `.venv` is never selected:

```powershell
py -V:PythonCore/3.13 .\launch_windows.py --page sensors
```

The normal source launch uses the direct readers even without a compiled helper.
For protected CPU/board access, follow **Install sensor driver → Restart as
administrator** above. No automatic compilation or external monitoring app is
required. Unsupported sensors remain unavailable.

For a development computer whose existing policy permits unsigned code, the
explicit command `& "$env:LOCALAPPDATA\Weaselware\.venv-psf313\Scripts\python.exe" -m weaselware.providers.hardware_runtime --build`
can compile a local reader using Windows .NET Framework 4.7.2+. It verifies the
pinned upstream archive and checks the bridge protocol before publishing a cache
revision under `%LOCALAPPDATA%\Weaselware\hardware`. This is an unsigned development
build, not an end-user installation or a fix for Application Control. Without
`--build` the command only locates an existing reader. Do not retry this build on a
computer that has already rejected it by policy.

## Release build and verification

Python dependencies are unchanged and remain managed by uv. The **release build machine** uses a .NET SDK:

```powershell
winget install --id Microsoft.DotNet.SDK.10 -e
.\scripts\build-hardware.ps1
py -V:PythonCore/3.13 .\launch_windows.py --page sensors
```

The regular `scripts/build.ps1` calls the hardware build automatically and places the helper/dependencies/licenses/source archive in the installer. The .NET SDK is not required on users' computers. Native dependencies resolve through NuGet; a lockfile is generated and included in build notices. Commit the resolved lockfile after the first successful Windows build for subsequent reproducibility. Signed releases also sign the helper and unsigned dependency DLLs through the existing signing step.

The SDK project links `src/weaselware/assets/hardware/Program.cs`, the same source
shipped in the Python package for explicit developer builds. The helper's `--self-test`
checks assembly loading and protocol output without opening hardware. Windows CI
also invokes the unsigned developer build separately from the SDK release build.

Both Windows compilation paths and the helper protocol self-test passed in the
[verified GitHub build](https://github.com/pureheroky/weaselware/actions/runs/48618488814).
The frozen and installed app also collected live basic metrics on the hosted VM.
Native CPU/board/GPU sensor and driver access still require real hardware testing;
no driver was installed on the runner. Local WSL interop cannot execute Windows
programs. Tests exercise checksum rejection, archive bounds and
paths, dependency copying, compiler timeout/cancellation, atomic publication,
protocol failure, cache reuse, no compilation during normal collection, policy
retry suppression, independent NVIDIA fallback, retained errors and UI recovery
using explicit doubles. These checks
do not establish physical-device support. A Windows-only storage integration test
checks discovery and returns either supported data or explicit unknown state.
