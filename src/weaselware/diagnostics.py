"""Evidence-based heuristics. Findings describe hypotheses, never proven attribution."""

from __future__ import annotations

from .formatting import number, percent, size
from .models import Finding, Snapshot


def diagnose(sample: Snapshot) -> list[Finding]:
    findings: list[Finding] = []
    for disk in sample.disks:
        active, latency = disk.active, disk.latency_ms
        evidence = (
            f"{disk.name} · active {percent(active)} · response {number(latency, ' ms')}"
            f" · queue {number(disk.queue)}"
        )
        if active is not None and active >= 90:
            throughput = (disk.read_bps or 0) + (disk.write_bps or 0)
            if latency is not None and latency >= 20:
                title = "Disk requests are taking longer"
                explanation = (
                    "High active time and slow responses suggest small random requests, competing tasks, "
                    "or storage delays. A disk can be 100% busy at a low transfer rate: active time "
                    "measures time servicing requests, not bandwidth. Compare with the I/O process list."
                )
            elif throughput >= 30 * 1024**2:
                title = "Heavy data transfer"
                explanation = (
                    "The drive is almost continuously servicing requests and transferring substantial data. "
                    "Check copying, installation, updates, and processes with high I/O."
                )
            else:
                title = "High disk active time"
                explanation = (
                    "The drive is busy for most of this interval. This does not mean maximum bandwidth. "
                    "Compare response time, queue length, and process I/O to narrow down the cause."
                )
            findings.append(
                Finding(f"disk:{disk.key}", "critical", title, explanation, evidence, sample.timestamp)
            )
        elif latency is not None and latency >= 50 and (disk.iops or 0) > 0:
            findings.append(
                Finding(
                    f"latency:{disk.key}",
                    "warning",
                    "Elevated disk response time",
                    "Requests are taking over 50 ms on average. This is a single-interval observation; "
                    "watch several intervals to see whether delays persist.",
                    evidence,
                    sample.timestamp,
                )
            )

    if sample.memory_percent >= 90:
        paging = sample.pages_in is not None and sample.pages_in > 100
        findings.append(
            Finding(
                "memory",
                "critical" if sample.memory_percent >= 95 else "warning",
                "Memory pressure" + (" · pages are being read from disk" if paging else ""),
                "Windows may need to evict data from RAM more often. Sort processes by memory to find large working sets. "
                + (
                    "Page input includes the page file and memory-mapped files; it is not just pagefile.sys."
                    if paging
                    else "Process memory does not sum to used RAM: the kernel, cache, and shared pages also matter."
                ),
                f"Used {percent(sample.memory_percent)} · available {size(sample.memory_available)}"
                f" · page input {number(sample.pages_in, '/s', 0)}",
                sample.timestamp,
            )
        )
    if sample.cpu >= 85:
        top = max((p for p in sample.processes if p.cpu is not None), key=lambda p: p.cpu, default=None)
        findings.append(
            Finding(
                "cpu",
                "warning",
                "High processor utilization",
                "Check the process list and individual logical cores. Process CPU is normalized to total CPU capacity: "
                "one fully occupied thread on 8 logical cores is approximately 12.5%.",
                f"CPU {percent(sample.cpu)}"
                + (f" · top process: {top.name} ({percent(top.cpu)})" if top else ""),
                sample.timestamp,
            )
        )
    if sample.cpu < 85 and sample.cores and max(sample.cores) >= 95:
        core = max(range(len(sample.cores)), key=lambda index: sample.cores[index])
        findings.append(
            Finding(
                "core",
                "warning",
                "One logical core is nearly saturated",
                "An application can be limited by a single busy thread while overall CPU utilization stays low. "
                "Inspect logical core activity and compare the busiest processes.",
                f"CPU {core}: {percent(sample.cores[core])} · total CPU {percent(sample.cpu)}",
                sample.timestamp,
            )
        )
    for volume in sample.volumes:
        if volume.total > 0 and volume.free / volume.total < 0.1 and volume.free < 10 * 1024**3:
            findings.append(
                Finding(
                    f"space:{volume.mount}",
                    "critical" if volume.free < 2 * 1024**3 else "warning",
                    "A volume is running low on free space",
                    "Low free space can prevent updates, temporary files and application saves. "
                    "Review large files and Windows Storage settings before deleting anything.",
                    f"{volume.mount} · {size(volume.free)} free of {size(volume.total)}",
                    sample.timestamp,
                )
            )
    fresh = sample.sensors_checked is not None and 0 <= sample.timestamp - sample.sensors_checked <= 15
    if fresh:
        for sensor in sample.sensors:
            if sensor.kind != "temperature" or sensor.value is None:
                continue
            limit = sensor.critical is not None and sensor.value >= sensor.critical
            if limit or (sensor.group.casefold().startswith(("cpu", "gpu")) and sensor.value >= 95):
                findings.append(
                    Finding(
                        "temperature:" + sensor.key,
                        "critical" if limit else "warning",
                        "Temperature reached a reported limit" if limit else "A hardware temperature is high",
                        "Compare this sensor with the exact device specification. CPU package, GPU hotspot and memory "
                        "temperatures have different normal ranges. A high reading alone does not establish a cooling failure. "
                        "Check sustained load, airflow and whether performance is dropping.",
                        f"{sensor.device} · {sensor.name}: {number(sensor.value, ' °C')} · {sensor.source}",
                        sample.timestamp,
                    )
                )
    for drive in sample.drive_health:
        if not 0 <= sample.timestamp - drive.checked_at <= 180:
            continue
        if drive.passed is False:
            findings.append(
                Finding(
                    "smart:" + drive.key,
                    "critical",
                    "A drive reports a SMART warning",
                    "The device or Windows failure predictor reported a warning. Back up important files now, then review "
                    "the full SMART details and the drive vendor’s diagnostics. This is separate from utilization.",
                    f"{drive.name} · {drive.source}",
                    sample.timestamp,
                )
            )
        elif drive.percentage_used is not None and drive.percentage_used >= 100:
            findings.append(
                Finding(
                    "endurance:" + drive.key,
                    "warning",
                    "A drive reached its reported endurance estimate",
                    "The reported endurance-used estimate reached 100% or more. This is not a countdown or proof of immediate failure. "
                    "Verify backups and review the drive vendor’s endurance and replacement guidance.",
                    f"{drive.name} · endurance used {drive.percentage_used}%",
                    sample.timestamp,
                )
            )
        elif any(
            value is not None and value > 0
            for value in (drive.media_errors, drive.uncorrected_read_errors, drive.uncorrected_write_errors)
        ):
            findings.append(
                Finding(
                    "media:" + drive.key,
                    "warning",
                    "A drive has recorded uncorrected errors",
                    "These lifetime counters record unrecovered storage or data-transfer errors reported by the source. "
                    "They do not prove physical drive failure or a new error in this interval. Verify backups and check whether the counters grow.",
                    f"{drive.name} · lifetime media/data errors {number(drive.media_errors, digits=0)}"
                    f" · read {number(drive.uncorrected_read_errors, digits=0)} · write {number(drive.uncorrected_write_errors, digits=0)}",
                    sample.timestamp,
                )
            )
    if sample.battery and not sample.battery.plugged and sample.battery.percent <= 15:
        findings.append(
            Finding(
                "battery",
                "warning",
                "Battery charge is low",
                "Save your work and connect the charger. Remaining time is an operating-system estimate and changes with load.",
                f"Charge {percent(sample.battery.percent)}",
                sample.timestamp,
            )
        )
    if not findings:
        findings.append(
            Finding(
                "healthy",
                "ok",
                "No obvious bottlenecks right now",
                "There is no high overall load in this interval. Short spikes and individual core load are visible "
                "in the charts. Select a resource to investigate further.",
                timestamp=sample.timestamp,
            )
        )
    return findings
