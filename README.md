![Weaselware — understand what is slowing your PC](assets/readme-header.svg)

<p align="center">
  <a href="https://github.com/pureheroky/weaselware/releases/latest/download/Weaselware-0.1.1-windows-x64-Setup-unsigned.exe">
    <img src="assets/download-windows.svg" alt="Download for Windows" width="252" height="52">
  </a>
</p>
<p align="center">
  <sub>Windows 10 (1809+) / 11 · x64 · v0.1.1 · Unsigned installer</sub>
</p>
<p align="center">
  <a href="https://github.com/pureheroky/weaselware/releases/latest">Release notes</a>
  · <a href="https://github.com/pureheroky/weaselware/releases">All releases</a>
  · <a href="#license">License</a>
</p>

Find busy processes, understand disk bottlenecks and check your hardware in one
clear Windows application. Live measurements, readable explanations and a minimal
charcoal-and-red interface.

![System overview with CPU, memory, disk, network and process activity](docs/overview.png)

<p align="center"><sub>System overview · demo data</sub></p>

## Features

| View | What it helps you understand |
| --- | --- |
| **Live activity** | CPU and individual cores, RAM, disk activity, latency, queue length and network traffic. |
| **Processes** | Search and sort CPU, memory and I/O usage; inspect executable paths and command lines. |
| **System information** | Processor, graphics, motherboard, BIOS, memory modules, drives and operating system. |
| **Sensors & SMART** | Temperatures, fans, power, clocks and drive health where the hardware exposes them. |
| **Health** | Current load and recent Windows errors, with explanations, original details and suggested next steps. |
| **Large folders** | Scan a folder or local drives and rank the top 100 by space on disk or file size. |
| **History & reports** | Up to 30 minutes of charts, CSV/JSON export and live summaries in the system tray. |

<details>
<summary>Explore disk diagnostics and large-folder scanning</summary>

**Disk diagnostics** · demo data

![Disk diagnostics showing active time, throughput, latency and queue length](docs/disk-diagnostics.png)

**Large folders** · demo data

![Large-folder results ranked by space on disk](docs/large-folders.png)

</details>

## Install

1. Download the Windows installer using the button above.
2. Choose an installation folder in setup, then select **Install**.
3. Open **Weaselware** from Start or the desktop.

Python and application dependencies are bundled. No uv, terminal commands or
GitHub account are needed to download and use the installer.

The installer is currently **unsigned**. Windows security may warn about or block
it; trusted publisher signing is not available yet.

<details>
<summary>Windows 11: turn off Smart App Control if it blocks installation</summary>

**This is an optional, system-wide change that reduces protection for all apps.**
Smart App Control has no exception for a single application. Read the notes below
before changing it.

1. Open **Start → Windows Security**.
2. Select **App & browser control → Smart App Control settings**.
3. Select **Off** and confirm the Windows prompt.
4. Run the Weaselware installer again.

To restore the protection, return to the same settings and select **On**, if it is
available. Recent Windows updates allow re-enabling it without reinstalling;
older builds or some device states may require a Windows reset or reinstall.
Check Microsoft's guidance before turning it off. Re-enabling it may block the
unsigned application again.

[Windows Security settings](https://support.microsoft.com/en-gb/windows/security/windows-security/app-browser-control-in-the-windows-security-app)
· [Microsoft Smart App Control FAQ](https://support.microsoft.com/en-gb/windows/security/threat-malware-protection/smart-app-control-frequently-asked-questions)

</details>

## Everyday use

Choose a resource in the sidebar. Select **1m / 5m / 15m / 30m** to change the
chart period and hover to inspect individual measurements. **Pause** freezes the
view while collection continues. **Export report** saves the displayed data.

For storage space, open **Large folders → Scan**. Scans support pause, resume
and stop. Nested folder sizes overlap and should not be added together.

| Shortcut | Action |
| --- | --- |
| <kbd>Ctrl</kbd> + <kbd>Space</kbd> | Pause or resume the view |
| <kbd>Ctrl</kbd> + <kbd>F</kbd> | Search processes |
| <kbd>Ctrl</kbd> + <kbd>E</kbd> | Export a report |
| <kbd>Ctrl</kbd> + <kbd>,</kbd> | Open Preferences |

## Understanding the readings

**100% disk activity can happen at a low transfer rate.** Check response time and
queue length alongside throughput. Process I/O includes cached, network and
other device activity; it helps identify candidates to investigate, rather than
proving which file caused a specific disk request.

Hardware readings depend on the device, controller, driver and access level.
Some CPU/board readings require **Sensors → Install sensor driver** and an
administrator restart. Missing readings are shown explicitly. An unsupported
SMART request does not mean a drive is failing.
[Hardware support details →](docs/hardware-monitoring.md)

Monitoring stays on your computer. Exported reports may include executable paths,
command lines, network addresses and Windows event messages.

## License

Weaselware's own code is licensed under [MIT](LICENSE).
[Third-party components](THIRD-PARTY-NOTICES.txt) retain their original licenses.

[Build or run from source →](docs/windows-distribution.md)
