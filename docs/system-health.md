# System and Health

System provides the essential hardware and OS information in one page. Health explains current measured load and recent recorded Windows problems. Both use the English interface, Inter and the existing black/red theme.

## System

On Windows, the inventory includes:

- Windows edition, version/build, architecture, computer name and reported computer manufacturer/model.
- Each processor's model, physical/logical core counts and socket.
- Usable RAM, reported system RAM, each populated memory module's locator/capacity/manufacturer/part number and reported configured clock.
- GPU models and driver versions.
- Motherboard manufacturer/model/revision and BIOS vendor/version.
- Physical drive index/model/capacity/reported interface/firmware.
- IP-enabled adapter names and addresses.

Inventory refreshes in the background approximately every 5 minutes. Uptime, usable/available RAM and process counts follow the normal live sampling interval. Values can be selected individually; **Copy details** copies the inventory to the local clipboard.

The provider uses Windows CIM via the system PowerShell executable. Queries are read-only, run without profile scripts or policy overrides, and have a 15-second timeout. Slow inventory work runs in a daemon thread inside the separate collector process, not in the GUI or the live sampling loop. Closing cancels an active query. No additional PyPI dependency is needed.

Missing OEM properties remain unavailable. A failed query retains previous information with an error message and its original check time. Without Windows, the page shows basic OS/CPU/RAM information and explains the reduced scope.

Reported storage interface values can describe the controller rather than the drive's marketing bus type. Memory clocks are shown in the units reported by [Win32_PhysicalMemory](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-physicalmemory); these are not a memory benchmark. GPU VRAM is deliberately omitted because the [Win32_VideoController AdapterRAM field](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-videocontroller) is 32-bit and is unsuitable for reliably displaying modern VRAM capacity. Temperature and SMART readings are available on [Sensors](hardware-monitoring.md), subject to hardware/driver access. Hardware stress tests are not included.

## Health

Current observations use the latest displayed measurement. They include high total CPU, a nearly saturated logical core, RAM pressure, busy/slow disks and mounted volumes with both less than 10% and less than 10 GiB free. A moving busy thread is treated as one continuous condition instead of creating a new journal event for each core. A low-space observation becomes critical below 2 GiB free. Thresholds identify something worth investigating; they do not establish failed hardware.

Each observation shows measured evidence, a plain-English explanation, concrete checks and a button to the relevant resource page. Observations clear when the condition clears. The existing Pause action freezes the displayed measurement; background collection continues.

The Windows event section reads at most 40 newest Critical/Error/Warning records from each of System and Application, combines them, and displays the newest 40 from the past 24 hours. It refreshes approximately every minute, outside the live metrics path. This is a bounded recent view, not a complete log audit. Queries can take up to 15 seconds; the check time and partial-read/access errors are visible. If a later read fails, previous results remain visible with a stale/incomplete warning.

Windows events are separate from current-load observations. A past crash can remain listed after the current load returns to normal. No matching records is shown only after a successful read; blocked or inaccessible logs are not presented as a clean system.

Event interpretation matches **both provider and ID**, rather than assuming an ID has one global meaning. There is specific guidance for unexpected shutdowns, common storage I/O events, display recovery, application crashes/hangs, WHEA reports and low virtual memory. Other events show general instructions to inspect the original message and timing. For example, [Microsoft's Event 41 guidance](https://learn.microsoft.com/en-us/troubleshoot/windows-client/performance/event-id-41-restart) explains that the record alone does not identify a cause; the application does not diagnose a broken PSU from it.

Select a row to see meaning, next steps and an expandable original message. Messages may be in the OS/provider's original language. A provider that cannot format a message is shown explicitly. Selection survives a refresh if the record remains in the list. The [Get-WinEvent documentation](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.diagnostics/get-winevent?view=powershell-5.1) describes the log query and potential access restrictions. The application does not request elevation or change Windows security policies.

The original message expands directly within the event section, with no additional
card or editor frame. Text is selectable and copyable, including with the keyboard.
Its height follows the message, long identifiers wrap, and scrolling stays with the
page. See the [actual Qt capture with expanded details](event-details.png) and the
[interface design guide](interface-design.md).

## Exports and verification

Full JSON reports include inventory with source/check time and recent event records. Original event text can contain application paths or device information, and inventory includes the computer name and IP addresses. These records are stored only in the current snapshot; 30-minute metric history does not duplicate them. Copy/export are explicit local user actions; there is no remote upload.

Demo screenshots use labelled synthetic inventory and illustrative events. Linux tests cover normalization, unknown values, repeated refresh, bounded/deduplicated events, timeout/cancellation handling, nonblocking sampling access, error states, event explanations, live page updates and navigation. Native Windows CIM/event query integration is provided as a Windows-only test and has not run in this Linux workspace.
