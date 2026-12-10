"""Plain-English next steps tied to observed load or a provider-qualified Windows event."""

from __future__ import annotations

from dataclasses import dataclass

from .diagnostics import diagnose
from .models import Snapshot, SystemEvent


@dataclass(frozen=True, slots=True)
class Guidance:
    title: str
    meaning: str
    steps: tuple[str, ...]
    resource: str


LOAD_STEPS = {
    "temperature": (
        "sensors",
        (
            "Open Sensors and compare the value, sensor name and source.",
            "Check the exact device’s temperature limit and sustained load before assuming overheating.",
        ),
    ),
    "smart": (
        "sensors",
        (
            "Back up important data before further troubleshooting.",
            "Open Sensors → Storage health / SMART to review device warnings and attributes.",
            "Use the drive vendor’s diagnostics and support guidance.",
        ),
    ),
    "endurance": (
        "sensors",
        (
            "Verify backups and review the device’s reported endurance used.",
            "Check the drive vendor’s endurance and replacement guidance.",
        ),
    ),
    "media": (
        "sensors",
        (
            "Verify backups and note the current media/data error count.",
            "Look for increases and related storage events. A lifetime count does not prove a new error right now.",
        ),
    ),
    "battery": ("sensors", ("Save your work and connect a charger.",)),
    "disk": (
        "disk",
        (
            "Open Disk diagnostics and compare active time with response time and queue length.",
            "Sort processes by Total I/O to find candidates, such as copies, updates or installations.",
            "If it persists while idle, check recent storage events below. Process I/O does not prove which physical drive was accessed.",
        ),
    ),
    "latency": (
        "disk",
        (
            "Watch the response-time graph over several intervals.",
            "Compare the queue and I/O activity before judging whether a delay is persistent.",
        ),
    ),
    "memory": (
        "memory",
        (
            "Sort processes by Memory (RSS) and review the largest working sets.",
            "Close unneeded applications after saving work and check whether available RAM recovers.",
            "Page input can include memory-mapped files; it does not prove that the page file is the cause.",
        ),
    ),
    "cpu": (
        "cpu",
        (
            "Sort processes by CPU to see the busiest tasks.",
            "Check whether this is expected work such as compiling, updating or rendering.",
            "If it stays high while idle, inspect the process path and command line in process details.",
        ),
    ),
    "core": (
        "cpu",
        (
            "Open Processor to compare individual logical cores.",
            "A task can be limited by one thread even when the total CPU percentage looks low.",
        ),
    ),
    "space": (
        "disk",
        (
            "Open Windows Settings → System → Storage and review space usage.",
            "Move or remove files you recognize after checking that they are backed up.",
            "Do not delete system folders or disable the page file as a quick fix.",
        ),
    ),
}


def current_guidance(sample: Snapshot):
    result = []
    for finding in diagnose(sample):
        if finding.level == "ok":
            continue
        resource, steps = LOAD_STEPS.get(
            finding.key.split(":")[0], ("overview", ("Compare several samples before drawing a conclusion.",))
        )
        result.append((finding, Guidance(finding.title, finding.explanation, steps, resource)))
    return sorted(result, key=lambda pair: pair[0].level != "critical")


def explain_event(event: SystemEvent) -> Guidance:
    provider, number = event.provider.casefold(), event.event_id
    if (provider == "microsoft-windows-kernel-power" and number == 41) or (
        provider == "eventlog" and number == 6008
    ):
        return Guidance(
            "Windows did not shut down normally",
            "Windows recorded an unexpected shutdown. This can follow a crash, forced power-off or power loss. "
            "This event alone does not identify a faulty power supply or another failed component.",
            (
                "Check what happened just before the recorded time and whether there was a blue screen or power interruption.",
                "Look for related crash or hardware events at the same time. If shutdowns repeat, keep the event details for support.",
            ),
            "system",
        )
    if provider in {
        "disk",
        "storahci",
        "stornvme",
        "iastora",
        "iastorac",
        "storport",
        "microsoft-windows-storport",
    } and number in {7, 11, 51, 129, 153, 157}:
        return Guidance(
            "Windows reported a storage I/O problem",
            "The storage stack recorded a failed, retried or interrupted request. This is separate from high disk utilization. "
            "The event details are needed to identify the device and the exact operation.",
            (
                "Back up important files if errors recur.",
                "Compare the device in the original message with Disk diagnostics and look for repeated events.",
                "Check the drive vendor’s diagnostic tool and the relevant controller/drive driver before replacing hardware.",
            ),
            "disk",
        )
    if provider == "display" and number == 4101:
        return Guidance(
            "The display driver stopped responding",
            "Windows recorded a display-driver timeout and recovery. An application, driver or hardware instability may be involved.",
            (
                "Note which application was running and whether the screen froze.",
                "Check the GPU model and driver on System. If the event repeats, review recent driver changes with the GPU vendor.",
            ),
            "system",
        )
    if provider in {"application error", "application hang"} and number in {1000, 1002}:
        return Guidance(
            "An application crashed or stopped responding",
            "This event concerns the application named in the message. A past application crash does not mean the whole system is currently overloaded.",
            (
                "Read the application and faulting-module names in the original details.",
                "Save your work, reopen the affected application, and check its updates or support instructions if it repeats.",
            ),
            "processes",
        )
    if provider == "microsoft-windows-whea-logger":
        return Guidance(
            "Windows recorded a hardware error report",
            "WHEA records hardware-related error information. Corrected and uncorrected reports have different meanings; "
            "the component and status are in the original event. This does not by itself prove which part should be replaced.",
            (
                "Read the original error severity and component information.",
                "If repeated or accompanied by crashes, save the details and review firmware, drivers and recent hardware/clock changes with support.",
            ),
            "system",
        )
    if provider == "microsoft-windows-resource-exhaustion-detector" and number == 2004:
        return Guidance(
            "Windows reported low virtual memory",
            "Windows detected virtual-memory pressure at the recorded time. That is different from the current RAM percentage.",
            (
                "Review processes named in the original message.",
                "Open Memory to compare current usage and check whether the problem is recurring.",
            ),
            "memory",
        )
    return Guidance(
        "Review the Windows event details",
        "Windows recorded this event in the indicated log. Its meaning depends on both the event ID and provider. "
        "A warning or past error is not proof of a current bottleneck.",
        (
            "Read the original message and check the recorded time.",
            "Look for repeats that coincide with the problem you experienced. Use the provider and event ID when looking up official support guidance.",
        ),
        "system",
    )
