from __future__ import annotations

from PySide6.QtCore import QProcess, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..formatting import duration, number, size
from ..platform_windows import is_administrator, restart_elevated, sensor_driver_command
from .components import (
    AlertMessage,
    ChartPanel,
    ComboBox,
    Disclosure,
    ReadOnlyText,
    StatStrip,
    button,
    label,
    panel,
)
from .system_pages import selectable, time_text
from .theme import RED


def sensor_value(sensor):
    return number(
        sensor.value,
        " " + sensor.unit,
        0 if sensor.kind in {"fan", "clock"} else 3 if sensor.kind == "voltage" else 1,
    )


class SensorsPage(QWidget):
    elevate = Signal()

    def __init__(self):
        super().__init__()
        self.sample = None
        self.history = None
        self.seconds = 60
        self._keys = None
        self._chart_stamp = None
        self._drive_stamp = None
        self._drive_keys = None
        self._detail_keys = None
        self._detail_values = []
        self._driver_installing = False
        self._driver_setup_error = ""
        self._driver_setup_severity = "error"
        self.driver_setup = QProcess(self)
        self.driver_setup.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.driver_setup.finished.connect(self._driver_finished)
        self.driver_setup.errorOccurred.connect(self._driver_failed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        self.strip = StatStrip(
            ["CPU · hottest reported", "GPU · hottest reported", "Drive · hottest reported", "Battery"]
        )
        for value in self.strip.values[:3]:
            value.setToolTip(
                "Maximum of reported sensors. CPU core/package, GPU hotspot and drive temperatures have different operating limits."
            )
        layout.addWidget(self.strip)
        self.status = label("Reading hardware sensors…", "muted", wrap=True)
        layout.addWidget(self.status)
        self.sensor_alert = AlertMessage()
        layout.addWidget(self.sensor_alert)
        self.access = QWidget()
        access = QHBoxLayout(self.access)
        access.setContentsMargins(0, 0, 0, 0)
        self.driver = button("Install sensor driver", "info")
        self.driver.setToolTip(
            "Install official signed PawnIO through Windows App Installer. Windows may ask for administrator approval."
        )
        self.driver.clicked.connect(self._install_driver)
        access.addWidget(self.driver)
        self.admin = button("Restart as administrator", "system")
        self.admin.setToolTip(
            "Restart Weaselware to read protected sensors and SMART data. Administrator rights do not override Application Control."
        )
        self.admin.clicked.connect(self._elevate)
        access.addWidget(self.admin)
        access.addStretch()
        layout.addWidget(self.access)
        options = QHBoxLayout()
        self.selector = ComboBox()
        self.selector.setMinimumWidth(280)
        self.selector.currentIndexChanged.connect(self._selection)
        options.addWidget(self.selector, 1)
        layout.addLayout(options)
        self.chart = ChartPanel(
            "Sensor history", "Original measurements · missing readings remain gaps", maximum=None
        )
        self.chart.chart.minimum = None
        layout.addWidget(self.chart)
        self.hardware_frame, box = panel()
        box.addWidget(label("Hardware readings", "sectionTitle"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Device", "Sensor", "Value", "Source"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 240)
        self.table.setMinimumHeight(265)
        self.table.cellClicked.connect(self._row_selected)
        box.addWidget(self.table)
        box.addWidget(
            label(
                "CPU and motherboard sensors can require the signed PawnIO driver and administrator rights. "
                "An ACPI thermal zone is not a CPU package reading. No driver is installed automatically.",
                "muted",
                wrap=True,
            )
        )
        layout.addWidget(self.hardware_frame)
        self.drive_frame, self.drive_box = panel()
        self.drive_box.addWidget(label("Storage health / SMART", "sectionTitle"))
        self.drives = ComboBox()
        self.drives.currentIndexChanged.connect(self._drive_selection)
        self.drive_box.addWidget(self.drives)
        self.drive_status = label("Reading storage health…", "muted", wrap=True)
        self.drive_box.addWidget(self.drive_status)
        self.drive_alert = AlertMessage()
        self.drive_box.addWidget(self.drive_alert)
        self.drive_strip = StatStrip(
            ["SMART result", "Temperature", "Endurance used", "Power-on hours"], framed=False
        )
        self.drive_box.addWidget(self.drive_strip)
        self.drive_fields = QGridLayout()
        self.drive_fields.setColumnStretch(1, 1)
        self.drive_box.addLayout(self.drive_fields)
        self.attributes = QTableWidget(0, 7)
        self.attributes.setHorizontalHeaderLabels(
            ["ID", "Attribute", "Current", "Worst", "Threshold", "Raw", "State"]
        )
        self.attributes.verticalHeader().hide()
        self.attributes.setShowGrid(False)
        self.attributes.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.attributes.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 55), (2, 80), (3, 80), (4, 95), (5, 140), (6, 90)):
            self.attributes.setColumnWidth(column, width)
        self.attributes.setMinimumHeight(210)
        self.drive_box.addWidget(self.attributes)
        self.drive_technical = Disclosure("Technical details")
        self.drive_technical_text = ReadOnlyText()
        self.drive_technical.body_layout.addWidget(self.drive_technical_text)
        self.drive_box.addWidget(self.drive_technical)
        self.drive_note = label(
            "Passed means the device did not report a current SMART failure; it cannot guarantee future reliability. "
            "ATA raw fields are vendor-specific. Endurance used is not a prediction of remaining days. Unsupported USB/RAID controllers may hide SMART.",
            "muted",
            wrap=True,
        )
        self.drive_box.addWidget(self.drive_note)
        layout.addWidget(self.drive_frame)
        layout.addStretch()

    def _install_driver(self):
        if self.sample is None or self.sample.demo or self._driver_installing:
            return
        try:
            command = sensor_driver_command()
        except OSError:
            QDesktopServices.openUrl(QUrl("https://pawnio.eu/"))
            return
        self._driver_installing = True
        self._driver_setup_error = ""
        self.driver_setup.start(command[0], command[1:])
        self.render(self.sample, self.history, self.seconds)

    def _driver_failed(self, error):
        self._driver_installing = False
        self._driver_setup_severity = "error"
        self._driver_setup_error = "Sensor driver setup could not start. " + self.driver_setup.errorString()
        if self.sample:
            self.render(self.sample, self.history, self.seconds)

    def _driver_finished(self, code, status):
        self._driver_installing = False
        self._driver_setup_severity = "warning" if code == 3010 else "error"
        output = bytes(self.driver_setup.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        if status != QProcess.ExitStatus.NormalExit or (code & 0xFFFFFFFF) not in {0, 3010, 0x8A15002B}:
            self._driver_setup_error = f"Sensor driver setup did not finish (exit {code}). " + output[-1200:]
        elif code == 3010:
            self._driver_setup_error = "The sensor driver was installed. Restart Windows to finish setup."
        else:
            self._driver_setup_error = ""
        if self.sample:
            self.render(self.sample, self.history, self.seconds)

    def _elevate(self):
        try:
            if restart_elevated():
                self.elevate.emit()
        except OSError as error:
            self.status.setText(str(error))

    def _row_selected(self, row, column):
        if self.sample and 0 <= row < len(self.sample.sensors):
            self.selector.setCurrentIndex(self.selector.findData(self.sample.sensors[row].key))

    def _selection(self):
        self._chart_stamp = None
        if self.sample:
            self.render(self.sample, self.history, self.seconds)

    def _drive_selection(self):
        self._drive_stamp = None
        if self.sample:
            self.render(self.sample, self.history, self.seconds)

    def render(self, sample, history, seconds):
        self.sample, self.history, self.seconds = sample, history, seconds
        sensors = sample.sensors

        def hottest(group):
            values = [
                s.value
                for s in sensors
                if s.kind == "temperature"
                and s.value is not None
                and (
                    s.group.casefold().startswith(group)
                    or (group == "cpu" and s.key.startswith(("/amdcpu/", "/intelcpu/")))
                )
            ]
            return number(max(values), " °C") if values else "—"

        temps = [d.temperature for d in sample.drive_health if d.temperature is not None]
        battery = sample.battery
        self.strip.update_values(
            [
                hottest("cpu"),
                hottest("gpu"),
                number(max(temps) if temps else None, " °C"),
                number(battery.percent, "%", 0) if battery else "Not detected",
            ]
        )
        battery_note = ""
        if battery:
            battery_note = " · Battery: " + ("AC power" if battery.plugged else "on battery")
            if not battery.plugged and battery.seconds_left is not None:
                battery_note += f" · estimated {duration(battery.seconds_left)} remaining"
        self.status.setText(
            f"Sensors checked: {time_text(sample.sensors_checked)} · native reader every 2 s; compatibility reader about every 5 s"
            + battery_note
        )
        usable = any(s.value is not None for s in sensors)
        policy_blocked = "Windows Application Control blocked" in sample.sensors_error
        if self._driver_installing:
            self.sensor_alert.set_message(
                "Installing sensor driver",
                "Complete the Windows administrator prompt. Live monitoring continues.",
                severity="warning",
            )
        elif self._driver_setup_error:
            self.sensor_alert.set_message(
                "Sensor driver setup", self._driver_setup_error, severity=self._driver_setup_severity
            )
        elif sample.sensors_error or not usable:
            preparing = sample.sensors_error.startswith("Preparing sensors:")
            self.sensor_alert.set_message(
                "Windows blocked the sensor component"
                if policy_blocked
                else "Preparing hardware sensors"
                if preparing
                else "Some sensor readings are unavailable"
                if usable
                else "Hardware sensors are unavailable",
                sample.sensors_error
                or "No sensor readings have been returned. Check hardware support and access permissions.",
                severity="error" if policy_blocked else "warning" if preparing or usable else "error",
            )
        else:
            self.sensor_alert.hide()
        self.selector.setVisible(usable)
        self.chart.setVisible(usable)
        self.hardware_frame.setVisible(bool(sensors))
        self.access.setVisible(not sample.demo and __import__("sys").platform == "win32")
        self.admin.setVisible(not sample.demo and not is_administrator())
        self.admin.setEnabled(__import__("sys").platform == "win32" and not self._driver_installing)
        self.driver.setText("Installing…" if self._driver_installing else "Install sensor driver")
        self.driver.setEnabled(not sample.demo and not self._driver_installing)
        keys = tuple((s.key, s.device, s.name, s.unit, s.source) for s in sensors)
        if keys != self._keys:
            selected = self.selector.currentData()
            self.selector.blockSignals(True)
            self.selector.clear()
            self.table.setRowCount(len(sensors))
            for i, sensor in enumerate(sensors):
                self.selector.addItem(f"{sensor.device} · {sensor.name}", sensor.key)
                for column, value in enumerate(
                    (sensor.device, sensor.name, sensor_value(sensor), sensor.source)
                ):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.table.setItem(i, column, item)
                self.table.setRowHeight(i, 36)
            index = self.selector.findData(selected)
            self.selector.setCurrentIndex(index if index >= 0 else 0)
            self.selector.blockSignals(False)
            self._keys = keys
            self._chart_stamp = None
        for i, sensor in enumerate(sensors):
            value = sensor_value(sensor)
            if self.table.item(i, 2).text() != value:
                self.table.item(i, 2).setText(value)
        selected = next((s for s in sensors if s.key == self.selector.currentData()), None)
        stamp = (sample.sensors_checked, seconds, self.selector.currentData())
        if stamp != self._chart_stamp:
            self._chart_stamp = stamp
            if selected:
                self.chart.current.setText(sensor_value(selected))
                self.chart.subtitle.setText(f"{selected.device} · {selected.name} · {selected.source}")
                self.chart.chart.formatter = lambda value: number(
                    value, " " + selected.unit, 3 if selected.kind == "voltage" else 1
                )

                index = self.selector.currentIndex()

                def sensor_at(s):
                    if 0 <= index < len(s.sensors) and s.sensors[index].key == selected.key:
                        return s.sensors[index].value
                    return next((v.value for v in s.sensors if v.key == selected.key), None)

                offset = sample.timestamp - sample.monotonic
                points = []
                previous = None
                for snapshot in history.window(seconds + 15):
                    checked = snapshot.sensors_checked
                    if checked is None or checked == previous:
                        continue
                    if previous is not None and checked - previous > 10:
                        points.append((previous - offset + 2, None))
                    points.append((checked - offset, sensor_at(snapshot)))
                    previous = checked
                self.chart.chart.set_series(
                    [(selected.name, RED, points)],
                    seconds=seconds,
                    end=(sample.sensors_checked - offset)
                    if sample.sensors_checked is not None
                    else sample.monotonic,
                    wall_offset=offset,
                )
            else:
                self.chart.current.setText("—")
                self.chart.chart.set_series([], seconds=seconds, end=sample.monotonic)
        drive_keys = tuple((d.key, d.name) for d in sample.drive_health)
        if drive_keys != self._drive_keys:
            selected_key = self.drives.currentData()
            self.drives.blockSignals(True)
            self.drives.clear()
            for key, name in drive_keys:
                self.drives.addItem(name, key)
            index = self.drives.findData(selected_key)
            self.drives.setCurrentIndex(index if index >= 0 else 0)
            self.drives.blockSignals(False)
            self._drive_keys = drive_keys
        drive = next((d for d in sample.drive_health if d.key == self.drives.currentData()), None)
        self.drive_status.setText(
            f"Storage checked: {time_text(sample.drive_health_checked)} · reads approximately every minute"
            + (f"\n{drive.source}" if drive else "")
        )
        drive_error = "\n".join(filter(None, (sample.drive_health_error, drive.error if drive else "")))
        if drive_error or not drive or drive.passed is False:
            self.drive_alert.set_message(
                "The drive reports a SMART failure"
                if drive and drive.passed is False
                else "SMART needs administrator access"
                if drive and drive.availability == "access_denied"
                else "SMART is not exposed by this controller"
                if drive and drive.availability == "unsupported"
                else "Windows reported a drive read error"
                if drive and drive.availability == "io_error"
                else "Windows blocked a storage component"
                if drive and drive.availability == "policy_blocked"
                else "Storage health is unavailable"
                if not drive
                else "Some storage health data is unavailable",
                drive_error
                or (
                    "Back up important data and check the drive manufacturer's diagnostic tool."
                    if drive
                    else "No storage health results were returned. Some controllers require administrator rights or do not expose SMART."
                ),
                severity="error"
                if not drive
                or sample.drive_health_error
                or drive.passed is False
                or drive.availability in {"io_error", "policy_blocked"}
                else "warning",
            )
        else:
            self.drive_alert.hide()
        self.drives.setVisible(bool(sample.drive_health))
        self.drive_strip.setVisible(bool(drive))
        self.drive_note.setVisible(bool(drive))
        diagnostics = ((sample.drive_health_diagnostics,) if sample.drive_health_diagnostics else ()) + (
            drive.technical_details if drive else ()
        )
        self.drive_technical.setVisible(bool(diagnostics))
        diagnostic_text = "\n".join(diagnostics)
        if self.drive_technical_text.toPlainText() != diagnostic_text:
            self.drive_technical_text.setPlainText(diagnostic_text)
        stamp = (sample.drive_health_checked, self.drives.currentData(), drive)
        if stamp != self._drive_stamp:
            self._drive_stamp = stamp
            self.drive_strip.update_values(
                [
                    "Passed"
                    if drive and drive.passed is True
                    else "Failed"
                    if drive and drive.passed is False
                    else "Not reported",
                    number(drive.temperature if drive else None, " °C"),
                    number(drive.percentage_used if drive else None, "%", 0),
                    number(drive.power_on_hours if drive else None, " h", 0),
                ]
            )
            details = (
                []
                if not drive
                else [
                    ("Available spare", number(drive.available_spare, "%", 0)),
                    ("Media/data errors", number(drive.media_errors, digits=0)),
                    ("Unsafe shutdowns", number(drive.unsafe_shutdowns, digits=0)),
                    ("Data read", size(drive.bytes_read)),
                    ("Data written", size(drive.bytes_written)),
                    *drive.details,
                ]
            )
            details = [(name, value) for name, value in details if value != "—"]
            detail_keys = tuple(name for name, value in details)
            if detail_keys != self._detail_keys:
                while self.drive_fields.count():
                    self.drive_fields.takeAt(0).widget().deleteLater()
                self._detail_values = []
                for i, (name, value) in enumerate(details):
                    self.drive_fields.addWidget(label(name, "muted", wrap=True), i, 0)
                    field = selectable(value)
                    self.drive_fields.addWidget(field, i, 1)
                    self._detail_values.append(field)
                self._detail_keys = detail_keys
            for field, (name, value) in zip(self._detail_values, details):
                field.setText(value)
            attrs = drive.attributes if drive else ()
            self.attributes.setVisible(bool(attrs))
            self.attributes.setRowCount(len(attrs))
            for row, attr in enumerate(attrs):
                for column, value in enumerate(
                    (
                        f"{attr.identifier:02X}",
                        attr.name,
                        str(attr.current),
                        str(attr.worst),
                        str(attr.threshold) if attr.threshold is not None else "—",
                        str(attr.raw),
                        "Failing" if attr.failing else "—",
                    )
                ):
                    item = self.attributes.item(row, column)
                    if item is None:
                        self.attributes.setItem(row, column, QTableWidgetItem(value))
                    elif item.text() != value:
                        item.setText(value)
