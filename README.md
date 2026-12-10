# Weaselware

A Windows system monitor that helps you understand what is using your CPU,
memory and disks, check your hardware, and investigate recent system problems.
Live charts, readable explanations and a minimal black-and-red interface.

**[Download for Windows](https://github.com/pureheroky/weaselware/releases/download/v0.1.0-preview.1/Weaselware-0.1.0-windows-x64-Setup-unsigned.exe)**
· [All releases](https://github.com/pureheroky/weaselware/releases)

![Weaselware overview — demo data](docs/overview.png)

## Features

- **Live monitoring:** CPU and individual cores, RAM, disk activity, response times,
  queue length, read/write speeds and network traffic.
- **Processes:** searchable, sortable CPU, memory and I/O usage, with executable
  paths, command lines and individual process details.
- **System information:** processor, graphics, motherboard, BIOS, memory modules,
  physical drives and operating system details in one place.
- **Sensors & SMART:** temperatures, fans, power, clocks, drive health and battery
  readings where the hardware and drivers expose them.
- **Health:** explanations of current load and recent Windows errors, with the
  original event details and suggested next steps.
- **Large folders:** manually scan local drives or a chosen folder, rank the top
  100 by space on disk or file size, open their locations and export the results.
- **History & reports:** up to 30 minutes of charts, CSV/JSON export, a view pause
  that keeps collection running, and live summaries in the system tray.

## Getting started

Requires **64-bit Windows 10 (1809+) or Windows 11**.

Download the installer above, run it, then open Weaselware from Start or the
desktop. Python and the application dependencies are included; no uv or terminal
setup is needed. A GitHub account is not required to download the installer.

The current release is an **unsigned preview**. Windows security may warn about
or block it; trusted publisher signing is not available yet.

For source setup, see [Windows development](docs/windows-distribution.md).

## Using Weaselware

Choose a resource in the sidebar to inspect it. Select **1m / 5m / 15m / 30m**
to change the chart period and hover to read individual measurements.
**Pause** freezes the displayed view; collection continues in the background.
**Export report** saves the displayed data.

For storage space, open **Large folders → Scan**, or select **Find large folders**
in Disk diagnostics. Scans support pause, resume and stop. Nested folder sizes
overlap; they should not be added together.

**Ctrl+Space** pauses/resumes the view, **Ctrl+F** focuses process search,
**Ctrl+E** exports, and **Ctrl+,** opens Preferences.

## Understanding the readings

A disk can be busy at 100% while transferring very little data. Check its
**response time** and **queue** alongside throughput. Process I/O covers all
devices and can include cached or network activity; it identifies candidates to
investigate rather than proving which file caused a particular disk request.

Hardware readings depend on the device, controller, driver and access level.
Some CPU/motherboard sensors require **Sensors → Install sensor driver** and an
administrator restart. Missing readings and query failures are shown explicitly;
an unsupported SMART request does not mean that a drive is failing.

Monitoring stays on your computer. Reports are saved only when you export them
and may contain executable paths, command lines, network addresses and event text.

## License

Weaselware's own code is licensed under [MIT](LICENSE).
[Third-party components](THIRD-PARTY-NOTICES.txt) retain their original licenses.
