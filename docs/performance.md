# Performance

Measured on 10 December 2026 in WSL2, Python 3.13.16, PySide6 6.12.1,
psutil 7.2.2, Qt offscreen rendering, 16 logical CPUs. These are local Linux
measurements, not Windows resource or frame-rate guarantees. Windows PDH,
PawnIO, NVIDIA and the bundled .NET sensor reader need native measurements.

## Before and after

The render workload uses a 1460×960 window, 3600 history samples (30 minutes at
0.5 seconds), 600 processes with changing values, and 40 updates per page.
Times include event processing and painting, with cProfile disabled.

| Work | Before | After |
| --- | ---: | ---: |
| Construct and show the first window, including demo prefill | 511.7 ms | 134.0 ms |
| Overview update, mean / p95 | 40.1 / 43.8 ms | 30.6 / 33.3 ms |
| Disk page update, mean / p95 | 67.1 / 69.0 ms | 51.8 / 55.0 ms |
| Processor page update, mean | 23.8 ms | 19.4 ms |
| Process page update, mean | 12.4 ms | 12.2 ms |
| GUI RSS after the render workload | 136.4 MiB | 120.9 MiB |

The runtime workload uses actual OS collection at 0.5 seconds, a one-minute
overview and 12 seconds each with the window visible and hidden. An external
supervisor samples the complete application process tree every 250 ms; its own
resources are excluded. A 20 ms Qt heartbeat is included in both application CPU
measurements. This short run is not a long-term leak or idle-battery test.

| Resource | Before | After |
| --- | ---: | ---: |
| Visible CPU, percent of one logical core | 2.21% | 2.21% |
| Hidden CPU, percent of one logical core | 1.08% | 0.99% |
| Visible process-tree peak RSS | 151.3 MiB | 139.6 MiB |
| Visible process-tree peak USS | 120.2 MiB | 109.0 MiB |
| Launch to initialized dashboard, observed by supervisor | 1.76 s | 1.51 s |

CPU at 100% in this report means one fully occupied logical core. Summed RSS can
count shared pages more than once; USS excludes shared pages and depends on access
and other running processes. Startup observation has up to one sampling interval
of uncertainty. Visible CPU did not improve measurably in this short run. After
optimization, event-loop timer delay p95 was about 0.25 ms and cached chart repaint
mean was 0.20 ms. These are Qt timings, not end-to-end mouse latency.

Raw results: [before](performance-before.json), [after](performance-after.json).
Repeat runs are needed to distinguish small changes from scheduling noise.

## Implementation

- Pages construct on first access and are reused. All readers still start during
  initialization; deferred UI construction never defers telemetry or errors.
- Hidden/minimized main windows retain live samples, history and tray updates
  without preparing invisible charts/tables. Restoring shows the latest data.
  Repeated render requests for the same view do not rebuild identical chart data.
- History shares immutable time windows between plots until the next sample.
  The selected physical drive is found once per historical frame for all disk plots.
- Dense plots retain endpoints, extrema and missing-data breaks per horizontal
  pixel. Single-pass bucket accounting avoids repeated scans and temporary sets.
  Antialiased strokes use bevel joins; original samples, scales, exports and hover
  values remain unchanged. No additional line simplification is applied.
- Chart raster caches are released when hidden. Pointer movement reuses the visible
  raster; a new measurement or resize redraws immediately. Compact charts do not
  build tooltip indexes they never use.
- Custom icons use a bounded cache. Closed Preferences dialogs are deleted rather
  than accumulating as children of the main window.
- Cached Windows policy diagnostics are never raised themselves. Fresh exceptions
  preserve their message and path without accumulating traceback frames on every
  blocked read. The executable is still launched only once after a policy rejection.
- Both background workers share latest-value handoff and bounded process cleanup.
  Collector interval changes during process startup are preserved. Collection stays
  in a separate process, with at most one unpublished GUI notification.
- Redundant mascot/ICO copies, the obsolete chart-only benchmark and generated
  caches were removed. Runtime, native reader and packaging use the bundled assets.

Collection remains live at the configured 0.5/1/2-second interval. Raw history and
export resolution are preserved. A busy GUI may display the freshest sample rather
than replaying a backlog; missing historical values are never invented.

## Reproduce

On Windows, set up the source application with
`py -V:PythonCore/3.13 launch_windows.py` first. Use its isolated environment for
the benchmark; do not run bare `uv run` from the WSL share.

```powershell
$WeaselPython = Join-Path $env:LOCALAPPDATA 'Weaselware\.venv-psf313\Scripts\python.exe'
& $WeaselPython scripts/benchmark_app.py --mode all --seconds 15 --updates 40 --output reports/performance.json
```

On a headless Linux developer machine:

```bash
QT_QPA_PLATFORM=offscreen uv run --no-sync python scripts/benchmark_app.py --mode all --seconds 15 --updates 40 --output reports/performance.json
```

Use `--mode runtime --seconds 60` for longer visible/hidden observation,
`--mode render` for the deterministic UI workload, or `--profile reports/ui.pstats`
for cProfile. Profiled render times include instrumentation overhead and must not
be compared directly with the unprofiled table. `--demo` uses synthetic readers
for the runtime phase; default runtime collection reads the real system. No folder
scan or driver installation starts as part of this benchmark.
