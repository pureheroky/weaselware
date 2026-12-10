from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..diagnostics import diagnose
from ..formatting import duration, number, percent, size
from ..history import History
from ..models import DiskSample, Snapshot
from .charts import CoreGrid
from .components import ChartPanel, ComboBox, Disclosure, MetricCard, StatStrip, button, label, panel
from .processes import ProcessTable
from .theme import AMBER, RED, ROSE, SOFT, TEXT


def plot(
    chart_panel, history: History, sample: Snapshot, seconds: int, series: list[tuple[str, str, object]]
) -> None:
    samples = history.window(seconds)
    plot_series(
        chart_panel,
        sample,
        seconds,
        [(name, color, [(s.monotonic, getter(s)) for s in samples]) for name, color, getter in series],
    )


def plot_series(chart_panel, sample: Snapshot, seconds: int, series) -> None:
    chart = chart_panel.chart if hasattr(chart_panel, "chart") else chart_panel
    chart.set_series(
        series,
        seconds=seconds,
        end=sample.monotonic,
        wall_offset=sample.timestamp - sample.monotonic,
    )


def disk_value(sample: Snapshot, key: str, field: str) -> float | None:
    disk = next((d for d in sample.disks if d.key == key), None)
    return getattr(disk, field) if disk else None


class OverviewPage(QWidget):
    navigate = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.cards: dict[str, MetricCard] = {}
        for key, title, color in (
            ("cpu", "Processor", RED),
            ("memory", "Memory", ROSE),
            ("disk", "Disk activity", RED),
            ("network", "Network", SOFT),
        ):
            card = MetricCard(title, key, color)
            card.clicked.connect(lambda resource=key: self.navigate.emit(resource))
            row.addWidget(card, 1)
            self.cards[key] = card
        layout.addLayout(row)
        middle = QHBoxLayout()
        middle.setSpacing(16)
        self.activity = ChartPanel("CPU utilization", "All logical cores")
        self.activity.setMinimumHeight(265)
        middle.addWidget(self.activity, 5)
        insight, insight_layout = panel()
        insight.setMinimumWidth(290)
        insight.setMaximumWidth(420)
        insight_layout.setSpacing(12)
        self.insight_title = label("Collecting metrics", wrap=True)
        self.insight_title.setStyleSheet("font-size: 19px; font-weight: 600;")
        insight_layout.addWidget(self.insight_title)
        self.insight_text = label("The first measurements will appear in a moment.", "muted", wrap=True)
        self.insight_text.setStyleSheet("font-size: 12px;")
        insight_layout.addWidget(self.insight_text)
        self.insight_evidence = label("", "muted", wrap=True)
        self.insight_evidence.setStyleSheet("font-size: 11px; color: #bca3aa;")
        insight_layout.addWidget(self.insight_evidence)
        insight_layout.addStretch()
        self.investigate = button("Disk details", "arrow-right")
        self.investigate.clicked.connect(self._investigate)
        insight_layout.addWidget(self.investigate)
        self.finding_resource = "disk"
        middle.addWidget(insight, 3)
        layout.addLayout(middle)
        process_frame, process_layout = panel()
        self.processes = ProcessTable(compact=True)
        process_layout.addWidget(self.processes)
        layout.addWidget(process_frame)

    def _investigate(self) -> None:
        self.navigate.emit(self.finding_resource)

    def render(self, sample: Snapshot, history: History, seconds: int) -> None:
        self.cards["cpu"].set_value(
            percent(sample.cpu), f"{len(sample.cores)} logical cores", alert=sample.cpu >= 85
        )
        self.cards["memory"].set_value(
            percent(sample.memory_percent),
            f"{size(sample.memory_used)} of {size(sample.memory_total)}",
            alert=sample.memory_percent >= 90,
        )
        disk = sample.busiest_disk
        self.cards["disk"].set_value(
            percent(disk.active) if disk else "—",
            disk.name if disk else "No disks available",
            alert=disk is not None and disk.active is not None and disk.active >= 90,
        )
        self.cards["network"].set_value(
            size(sample.receive_bps, rate=True), f"Upload {size(sample.send_bps, rate=True)}"
        )
        for key, getter in (
            ("cpu", lambda s: s.cpu),
            ("memory", lambda s: s.memory_percent),
            ("disk", lambda s: disk_value(s, disk.key, "active") if disk else None),
            ("network", lambda s: s.receive_bps),
        ):
            card = self.cards[key]
            card.chart.maximum = None if key == "network" else 100
            plot(card.chart, history, sample, seconds, [(key, card.color, getter)])
        self.activity.current.setText(percent(sample.cpu))
        plot(self.activity, history, sample, seconds, [("CPU", RED, lambda s: s.cpu)])
        findings = diagnose(sample)
        finding = next((f for f in findings if f.level == "critical"), findings[0])
        color = TEXT if finding.level == "ok" else AMBER if finding.level == "warning" else RED
        style = f"font-size: 19px; font-weight: 600; color: {color};"
        if self.insight_title.styleSheet() != style:
            self.insight_title.setStyleSheet(style)
        self.insight_title.setText(finding.title)
        self.insight_text.setText(finding.explanation)
        self.insight_evidence.setText(finding.evidence)
        self.finding_resource = (
            "sensors"
            if finding.key.split(":")[0] in {"temperature", "smart", "endurance", "media", "battery"}
            else "memory"
            if finding.key == "memory"
            else "cpu"
            if finding.key.split(":")[0] in {"cpu", "core"}
            else "disk"
        )
        self.investigate.setText(f"{self.finding_resource.capitalize()} details")
        self.processes.update_processes(sample.processes)


class ResourcePage(QWidget):
    find_folders = Signal()

    def __init__(self, resource: str) -> None:
        super().__init__()
        self.resource = resource
        self.last_sample: Snapshot | None = None
        self.last_history: History | None = None
        self.last_seconds = 60
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(18)
        self.selector = ComboBox()
        self.selector.setMinimumWidth(250)
        self.selector.currentIndexChanged.connect(self._selected)
        if resource in ("disk", "network"):
            row = QHBoxLayout()
            row.addWidget(label("Drive" if resource == "disk" else "Interface", "muted"))
            row.addWidget(self.selector)
            row.addStretch()
            if resource == "disk":
                find = button("Find large folders", "folders")
                find.clicked.connect(self.find_folders)
                row.addWidget(find)
            self.layout_.addLayout(row)
        titles = {
            "disk": ["Active time", "Average response", "Pending requests", "Transfers"],
            "cpu": ["Total utilization", "Logical cores", "Frequency", "System uptime"],
            "memory": ["In use", "Available", "Installed / usable", "Page input"],
            "network": ["Download", "Upload", "Combined traffic", "Interfaces"],
        }[resource]
        self.strip = StatStrip(titles)
        self.layout_.addWidget(self.strip)
        self.charts: dict[str, ChartPanel] = {}
        specs = {
            "disk": [
                ("active", "Active time", "Time servicing requests · not bandwidth", 100, None),
                (
                    "throughput",
                    "Read & write",
                    "Physical drive throughput · bytes per second",
                    None,
                    lambda v: size(v, rate=True),
                ),
                (
                    "latency",
                    "Response time",
                    "Average time per completed request",
                    None,
                    lambda v: f"{v:.0f} ms",
                ),
                (
                    "queue",
                    "Request queue",
                    "Requests pending at the instant of sampling",
                    None,
                    lambda v: f"{v:.1f}",
                ),
            ],
            "cpu": [("cpu", "Processor utilization", "All logical cores combined", 100, None)],
            "memory": [
                (
                    "memory",
                    "Physical memory",
                    "Used = total − available · includes OS and cache pressure",
                    100,
                    None,
                )
            ],
            "network": [
                (
                    "network",
                    "Network throughput",
                    "Download and upload · bytes per second",
                    None,
                    lambda v: size(v, rate=True),
                )
            ],
        }[resource]
        grid = QGridLayout()
        grid.setSpacing(16)
        for i, (key, title, subtitle, maximum, formatter) in enumerate(specs):
            chart = ChartPanel(title, subtitle, maximum=maximum, formatter=formatter)
            chart.setMinimumHeight(238)
            grid.addWidget(chart, i // 2, i % 2)
            self.charts[key] = chart
        self.layout_.addLayout(grid)
        if resource == "cpu":
            frame, box = panel()
            box.addWidget(label("Logical core activity", "sectionTitle"))
            box.addWidget(
                label(
                    "A single saturated core can limit an application even when total CPU is low.",
                    "muted",
                    wrap=True,
                )
            )
            self.cores = CoreGrid()
            box.addWidget(self.cores)
            self.layout_.addWidget(frame)
        explanation = Disclosure("About these metrics", framed=True)
        box = explanation.body_layout
        self.explanation_title = label("Understanding these numbers", "sectionTitle")
        box.addWidget(self.explanation_title)
        self.explanation = label("", "muted", wrap=True)
        self.explanation.setStyleSheet("font-size: 12px;")
        box.addWidget(self.explanation)
        self.extra = label("", "muted", wrap=True)
        self.extra.setStyleSheet("font-size: 12px; color: #c4a3ab;")
        if resource == "cpu":
            box.addWidget(self.extra)
        else:
            self.layout_.addWidget(self.extra)
        self.processes: ProcessTable | None = None
        if resource != "network":
            process_frame, process_box = panel()
            self.processes = ProcessTable(
                title="System-wide process I/O" if resource == "disk" else "Processes"
            )
            self.processes.table.sortByColumn(
                {"disk": 6, "cpu": 2, "memory": 3}[resource], Qt.SortOrder.DescendingOrder
            )
            process_box.addWidget(self.processes)
            self.layout_.addWidget(process_frame)
        self.layout_.addWidget(explanation)

    def _selected(self, index: int) -> None:
        if self.last_sample and self.last_history:
            self.render(self.last_sample, self.last_history, self.last_seconds)

    def _options(self, options: list[tuple[str, str]]) -> None:
        previous = self.selector.currentData()
        current = [
            (self.selector.itemText(i), self.selector.itemData(i)) for i in range(self.selector.count())
        ]
        if current == options:
            return
        self.selector.blockSignals(True)
        self.selector.clear()
        for text, key in options:
            self.selector.addItem(text, key)
        found = self.selector.findData(previous)
        self.selector.setCurrentIndex(found if found >= 0 else 0)
        self.selector.blockSignals(False)

    def render(self, sample: Snapshot, history: History, seconds: int) -> None:
        self.last_sample, self.last_history, self.last_seconds = sample, history, seconds
        if self.resource == "disk":
            self._options([(d.name, d.key) for d in sample.disks])
            key = self.selector.currentData()
            disk = next((d for d in sample.disks if d.key == key), DiskSample("", "Unavailable"))
            self.selector.setToolTip(f"Physical drive · Source: {disk.source}")
            self.strip.update_values(
                [
                    percent(disk.active),
                    number(disk.latency_ms, " ms"),
                    number(disk.queue),
                    number(disk.iops, " IOPS", 0),
                ]
            )
            fields = {field: [] for field in ("active", "latency_ms", "queue", "read_bps", "write_bps")}
            for frame in history.window(seconds):
                reading = next((drive for drive in frame.disks if drive.key == key), None)
                for field, points in fields.items():
                    points.append((frame.monotonic, getattr(reading, field) if reading else None))
            for field, chart_key, title, formatter in (
                ("active", "active", "Active time", percent),
                ("latency_ms", "latency", "Response", lambda v: number(v, " ms")),
                ("queue", "queue", "Queue", lambda v: number(v)),
            ):
                chart = self.charts[chart_key]
                chart.current.setText(formatter(getattr(disk, field)))
                plot_series(chart, sample, seconds, [(title, RED, fields[field])])
            self.charts["throughput"].current.setText(
                f"Read {size(disk.read_bps, rate=True)} · Write {size(disk.write_bps, rate=True)}"
            )
            plot_series(
                self.charts["throughput"],
                sample,
                seconds,
                [
                    ("Read", RED, fields["read_bps"]),
                    ("Write", SOFT, fields["write_bps"]),
                ],
            )
            self.explanation_title.setText("Why 100% can still mean a slow disk")
            self.explanation.setText(
                "Active time measures how long the drive is busy, not how much data it moves. Small random I/O "
                "can saturate a disk at just a few MiB/s. Response time shows how long requests take; "
                "queue length shows how many are pending. Thresholds are general clues, not a drive health test. "
                "The process list below covers all disks and other I/O. It cannot prove which process or file "
                "caused activity on the selected drive; exact file attribution requires an ETW trace."
            )
            volumes = "  ·  ".join(
                f"{v.mount}  {size(v.free)} free of {size(v.total)}" for v in sample.volumes
            )
            self.extra.setText("Free space · " + volumes if volumes else "")
            self.extra.setToolTip("All volumes. Capacity does not follow physical-drive selection.")
        elif self.resource == "cpu":
            self.strip.update_values(
                [
                    percent(sample.cpu),
                    str(len(sample.cores)),
                    number(sample.cpu_mhz / 1000 if sample.cpu_mhz else None, " GHz", 2),
                    duration(sample.uptime),
                ]
            )
            self.charts["cpu"].current.setText(percent(sample.cpu))
            plot(self.charts["cpu"], history, sample, seconds, [("CPU", RED, lambda s: s.cpu)])
            self.cores.set_values(sample.cores)
            self.explanation.setText(
                "Process CPU is normalized to the whole machine, matching the scale of the total graph. "
                "For example, one busy thread uses about 12.5% on 8 logical cores. Kernel work, interrupts, "
                "protected processes and sampling boundaries can make the process sum differ from total utilization."
            )
            self.extra.setText(
                "Frequency is refreshed every 15 seconds where supported; it may be a nominal OS value."
            )
        elif self.resource == "memory":
            self.strip.update_values(
                [
                    size(sample.memory_used),
                    size(sample.memory_available),
                    size(sample.memory_total),
                    number(sample.pages_in, " pages/s", 0),
                ]
            )
            self.charts["memory"].current.setText(percent(sample.memory_percent))
            plot(
                self.charts["memory"],
                history,
                sample,
                seconds,
                [("Used memory", ROSE, lambda s: s.memory_percent)],
            )
            self.explanation.setText(
                "Available memory includes reclaimable memory, not just completely empty RAM. "
                "RSS is a process working set and can include shared pages, so adding process rows does not "
                "equal used physical memory. Page input counts pages read from storage to resolve hard page faults; "
                "these may come from the page file or memory-mapped files."
            )
            self.extra.setText(
                f"Page file / swap usage: {size(sample.swap_used)} of {size(sample.swap_total)}"
            )
        elif self.resource == "network":
            self._options([("All interfaces", "__all__")] + [(n.name, n.name) for n in sample.networks])
            key = self.selector.currentData()

            def net_value(s: Snapshot, field: str) -> float | None:
                if key == "__all__":
                    return getattr(s, field)
                adapter = next((n for n in s.networks if n.name == key), None)
                return getattr(adapter, field) if adapter else None

            receive, send = net_value(sample, "receive_bps"), net_value(sample, "send_bps")
            total = receive + send if receive is not None and send is not None else None
            self.selector.setToolTip("Source: OS interface counters")
            self.strip.update_values(
                [
                    size(receive, rate=True),
                    size(send, rate=True),
                    size(total, rate=True),
                    str(len(sample.networks)),
                ]
            )
            self.charts["network"].current.setText(
                f"Down {size(receive, rate=True)} · Up {size(send, rate=True)}"
            )
            plot(
                self.charts["network"],
                history,
                sample,
                seconds,
                [
                    ("Download", RED, lambda s: net_value(s, "receive_bps")),
                    ("Upload", SOFT, lambda s: net_value(s, "send_bps")),
                ],
            )
            self.explanation.setText(
                "Rates come from interface byte counters. Loopback is excluded. VPN and virtual interfaces "
                "can count the same traffic more than once in the combined view; select a physical adapter "
                "for a clearer reading. Byte rates are not the same as your connection speed in bits/s."
            )
            self.extra.setText(
                "\n".join(
                    f"{n.name}   Download {size(n.receive_bps, rate=True)}   Upload {size(n.send_bps, rate=True)}"
                    for n in sample.networks
                )
            )
        if self.processes:
            self.processes.update_processes(sample.processes)


class ProcessesPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        frame, box = panel()
        self.processes = ProcessTable(title="All processes")
        self.processes.table.setMinimumHeight(550)
        box.addWidget(self.processes)
        layout.addWidget(frame)

    def render(self, sample: Snapshot, history: History, seconds: int) -> None:
        self.processes.update_processes(sample.processes)


class EventsPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.last_events = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        layout.addWidget(
            label(
                "Events mark the start of a high-load condition. Continuous overload is recorded once; "
                "a new event appears after the condition clears and recurs. Up to 100 events stay in this session.",
                "notice",
                wrap=True,
            )
        )
        frame, box = panel()
        box.addWidget(label("Load events", "sectionTitle"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time", "Level", "Observation", "Evidence"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 90)
        self.table.setColumnWidth(1, 100)
        self.table.setColumnWidth(3, 400)
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(430)
        self.table.itemSelectionChanged.connect(self._selected)
        box.addWidget(self.table)
        self.detail = label("No load events yet. Monitoring continues in the background.", "muted", wrap=True)
        box.addWidget(self.detail)
        layout.addWidget(frame)
        self.events = []

    def _selected(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self.events):
            self.detail.setText(self.events[row].explanation)

    def render(self, sample: Snapshot, history: History, seconds: int) -> None:
        events = list(history.events)
        if self.last_events == events:
            return
        self.last_events, self.events = events, events
        self.table.setRowCount(len(events))
        for row, event in enumerate(events):
            for col, value in enumerate(
                (
                    datetime.fromtimestamp(event.timestamp).strftime("%H:%M:%S"),
                    event.level.upper(),
                    event.title,
                    event.evidence,
                )
            ):
                item = QTableWidgetItem(value)
                item.setToolTip(event.explanation)
                self.table.setItem(row, col, item)
            self.table.setRowHeight(row, 43)
        if events:
            self.table.selectRow(0)
