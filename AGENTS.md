# Weaselware UI work

Read [docs/interface-design.md](docs/interface-design.md) before changing any UI.
Apply these rules to new screens and to adjacent components touched by a change.

- Keep the interface in English, with bundled Inter, the existing charcoal/red
  palette, custom control icons and standard Windows cursors.
- Use one bordered surface per logical section. Do not put a `panel()` or another
  framed card inside an existing panel. Group content with spacing and typography.
- Inside a panel, use the default flat `Disclosure` and `StatStrip(..., framed=False)`.
  Reserve `Disclosure(..., framed=True)` for standalone page sections.
- Show read-only explanations as selectable, wrapping plain text; use
  `ReadOnlyText` for event messages. Avoid editor-shaped boxes and separate
  scrolling for those messages.
  Editable fields, selectors and other interactive controls can retain their borders.
- Preserve live updates, clear missing/error states, keyboard access and copying.
  Do not simplify the UI by hiding necessary data or slowing collection.
- Review an actual Qt screenshot at 1120×760 and a larger window, including expanded
  details and long content. Check nested surfaces, text clipping and scrolling.
  Do not treat a successful render test as a visual review.

# Native sensor reader

- For Windows source launches, use `py -V:PythonCore/3.13 launch_windows.py`.
  Bare `uv run` from the WSL share can recreate/delete Linux `.venv` even with
  `--no-sync`. The launcher selects registered PythonCore, validates ctypes/libffi
  and unicodedata, isolates Windows packages in LOCALAPPDATA, and then uses that
  exact interpreter. Never recommend removing the shared `.venv` from Windows.

- The Python package and command are `weaselware`.
- Keep `src/weaselware/assets/hardware/Program.cs` compatible with C# 5. Source
  developers can explicitly compile it with Windows' .NET Framework compiler.
  The native SDK project links that same file; do not maintain a second copy.
- Normal launches must not download or compile sensor executables. Frozen releases
  use bundled readers/modules. Source runs can read CPU/board through Python ctypes
  and the official PawnIO driver, and GPUs through Windows WDDM/NVIDIA. No external
  monitoring application is required. Explicit developer builds must verify the pinned archive;
  a checksum does not establish trusted code signing or Application Control approval.
- Stop retrying an executable when Windows blocks it by policy. Preserve the reason
  and attempted path. Elevation and installing the CPU driver do not fix policy blocks
  on that executable; independent direct readers can still run.
- Keep PawnIO modules unmodified, pinned by SHA-256, with licenses and corresponding
  source packaged. The official driver verifies module signatures. Do not expose MSR
  writes or fan/PWM/clock/firmware controls. Restore affinity, logical device, bank
  and temporary monitor-space access in finally blocks under shared hardware mutexes.
- Driver installation must be an explicit user action with normal Windows approval.
  Keep the signed official edition; never change Application Control or use an
  unrestricted driver. Missing support stays unavailable. Unassigned motherboard
  temperature inputs must not be used to claim that the CPU or a component overheats.
- Route SMART by storage bus. Unsupported requests and access failures are not drive
  failure verdicts. Keep original diagnostics in flat, selectable technical details.
- Errors use `AlertMessage`, with red for unavailable data and amber for partial
  readings or preparation. Preserve the reason, copying and recovery. Hide empty
  sensor graphs/selectors instead of showing an arbitrary scale without a sensor.
