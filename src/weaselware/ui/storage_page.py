from __future__ import annotations

import csv
import io
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..formatting import size
from ..reports import save_atomic
from ..usage_worker import UsageWorker
from .components import AlertMessage, ComboBox, Disclosure, ReadOnlyText, StatStrip, button, label, panel
from .icons import icon
from .loading import LoadingIndicator


class FolderModel(QAbstractTableModel):
    HEADERS = ("Folder", "Size on disk", "File size", "Files", "Coverage")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = ()
        self.folder_icon = icon("folders")

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 0:
                return row.path
            note = "Measured subtotal; some entries were omitted.\n" if row.partial else ""
            return note + (
                f"{row.allocated:,} allocated bytes"
                if column == 1
                else f"{row.logical:,} logical bytes"
                if column == 2
                else f"{row.files:,} files"
                if column == 3
                else "Includes nested folders; hard links are allocated to the first path visited"
            )
        if role == Qt.ItemDataRole.DecorationRole and column == 0:
            return self.folder_icon
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(
                Qt.AlignmentFlag.AlignVCenter
                | (Qt.AlignmentFlag.AlignRight if column in (1, 2, 3) else Qt.AlignmentFlag.AlignLeft)
            )
        if role == Qt.ItemDataRole.DisplayRole:
            prefix = "≥ " if row.partial else ""
            return (
                row.path,
                prefix + size(row.allocated),
                prefix + size(row.logical),
                f"{row.files:,}",
                "Partial" if row.partial else "Measured",
            )[column]
        return None

    def replace_rows(self, rows):
        if rows == self.rows:
            return
        if len(rows) != len(self.rows):
            self.beginResetModel()
            self.rows = rows
            self.endResetModel()
            return
        # Preserve Qt selection/current indexes by path across live reordering.
        self.layoutAboutToBeChanged.emit()
        indexes = self.persistentIndexList()
        paths = [(self.rows[index.row()].path, index.column()) for index in indexes]
        self.rows = rows
        positions = {row.path: index for index, row in enumerate(rows)}
        self.changePersistentIndexList(
            indexes,
            [
                self.index(positions[path], column) if path in positions else QModelIndex()
                for path, column in paths
            ],
        )
        self.layoutChanged.emit()
        if rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, len(self.HEADERS) - 1))


def usage_csv(snapshot, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "Folder",
            "Size on disk (bytes)",
            "File size (bytes)",
            "Files",
            "Folders",
            "Coverage",
            "Scan state",
            "Scan roots",
        )
    )
    for row in rows:
        writer.writerow(
            (
                row.path,
                row.allocated,
                row.logical,
                row.files,
                row.folders,
                "Partial" if row.partial else "Measured",
                snapshot.state,
                " | ".join(snapshot.roots),
            )
        )
    return output.getvalue()


class StoragePage(QWidget):
    idle = Signal()

    def __init__(self, *, demo=False):
        super().__init__()
        self.demo = demo
        self.worker = None
        self.snapshot = None
        self._failure = ""
        self._paused = False
        self._dirty = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        layout.addWidget(
            label(
                "Find folders that occupy the most disk space. Scans run only when you start them.",
                "muted",
                wrap=True,
            )
        )
        controls = QHBoxLayout()
        self.scope = ComboBox()
        self.scope.addItem("All local drives", None)
        self.scope.setMinimumWidth(210)
        self.scope.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.scope.setAccessibleName("Folder scan location")
        controls.addWidget(self.scope, 1)
        self.browse_button = button("Choose folder", "folders")
        self.browse_button.clicked.connect(self.choose_folder)
        controls.addWidget(self.browse_button)
        self.scan_button = button("Scan", "search", primary=True)
        self.scan_button.clicked.connect(self.start_scan)
        controls.addWidget(self.scan_button)
        self.pause_button = button("Pause", "pause")
        self.pause_button.clicked.connect(self.toggle_pause)
        self.pause_button.hide()
        controls.addWidget(self.pause_button)
        self.stop_button = button("Stop", "close")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.hide()
        controls.addWidget(self.stop_button)
        layout.addLayout(controls)
        self.indicator = LoadingIndicator()
        self.indicator.hide()
        layout.addWidget(self.indicator)
        self.status = label("Choose a location, then select Scan.", "muted", wrap=True)
        layout.addWidget(self.status)
        self.current = ReadOnlyText()
        self.current.hide()
        layout.addWidget(self.current)
        self.alert = AlertMessage()
        layout.addWidget(self.alert)
        self.strip = StatStrip(("Counted on disk", "File size", "Files", "Folders"), framed=False)
        self.strip.hide()
        frame, content = panel()
        heading = QHBoxLayout()
        heading.addWidget(label("Largest measured folders", "sectionTitle"))
        heading.addStretch()
        self.metric_selector = ComboBox()
        self.metric_selector.addItems(("Size on disk", "File size"))
        self.metric_selector.setAccessibleName("Rank folders by")
        self.metric_selector.currentIndexChanged.connect(self._paint_snapshot)
        heading.addWidget(self.metric_selector)
        content.addLayout(heading)
        content.addWidget(self.strip)
        content.addWidget(
            label(
                "Top 100 subfolders · includes nested folders; rows must not be added together.",
                "muted",
                wrap=True,
            )
        )
        self.empty = label("No scan results yet.", "muted", wrap=True)
        content.addWidget(self.empty)
        self.model = FolderModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 124), (2, 116)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(column, width)
        for column in (3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumWidth(0)
        self.table.setFixedHeight(352)
        self.table.setAccessibleName("Largest folders; select a row to copy or open its path")
        self.table.hide()
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        content.addWidget(self.table)
        self.selected = ReadOnlyText()
        self.selected.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
        self.selected.hide()
        content.addWidget(self.selected)
        actions = QHBoxLayout()
        self.copy_button = button("Copy path", "copy")
        self.copy_button.clicked.connect(self.copy_path)
        self.copy_button.setEnabled(False)
        actions.addWidget(self.copy_button)
        self.open_button = button("Open folder", "folders")
        self.open_button.clicked.connect(self.open_folder)
        self.open_button.setEnabled(False)
        actions.addWidget(self.open_button)
        actions.addStretch()
        self.export_button = button("Export CSV", "export")
        self.export_button.clicked.connect(self.export)
        self.export_button.setEnabled(False)
        actions.addWidget(self.export_button)
        content.addLayout(actions)
        self.details = Disclosure("Scan details")
        self.detail_text = ReadOnlyText()
        self.details.body_layout.addWidget(self.detail_text)
        content.addWidget(self.details)
        layout.addWidget(frame)
        layout.addStretch()
        if demo:
            self.scan_button.setEnabled(False)
            self.browse_button.setEnabled(False)
            self.status.setText("Demo mode. Start Weaselware without --demo to scan your computer.")
        self._paint_details()

    def render(self, sample, history, seconds):
        if self._dirty:
            self._paint_snapshot()
        # Mounts are already collected by the live monitor; no filesystem work here.
        if self.is_running():
            return
        existing = {self.scope.itemData(i) for i in range(self.scope.count())}
        for volume in sample.volumes:
            if volume.mount not in existing:
                self.scope.addItem(volume.mount, volume.mount)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to measure")
        if path:
            index = self.scope.findData(path)
            if index < 0:
                self.scope.addItem(path, path)
                index = self.scope.count() - 1
            self.scope.setCurrentIndex(index)
            self.scope.setToolTip(path)

    def is_running(self):
        return self.worker is not None and self.worker.isRunning()

    def start_scan(self):
        if self.demo or self.is_running():
            return
        self._failure = ""
        self.snapshot = None
        self._paused = False
        self.model.replace_rows(())
        self._selection_changed()
        self.table.hide()
        self.strip.hide()
        self.empty.setText("Scanning… Results appear as subfolders finish.")
        self.empty.show()
        self.alert.hide()
        self.status.setText("Starting folder scan…")
        self.export_button.setEnabled(False)
        self.scope.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.scan_button.setEnabled(False)
        self.scan_button.hide()
        self.pause_button.setText("Pause")
        self.pause_button.setIcon(icon("pause"))
        self.pause_button.setEnabled(True)
        self.pause_button.show()
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.indicator.reset()
        self.indicator.show()
        root = self.scope.currentData()
        self.worker = UsageWorker((root,) if root else None, self)
        self.worker.ready.connect(self._take_latest, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def toggle_pause(self):
        if self.is_running():
            self._paused = not self._paused
            self.worker.set_paused(self._paused)
            self.pause_button.setText("Resume" if self._paused else "Pause")
            self.pause_button.setIcon(icon("play" if self._paused else "pause"))
            self.indicator.set_active(not self._paused)
            self.status.setText("Pausing scan…" if self._paused else "Resuming scan…")

    def stop(self):
        if self.is_running():
            self.worker.stop()
            self.pause_button.setEnabled(False)
            self.stop_button.setEnabled(False)
            self.status.setText("Stopping scan…")

    def _take_latest(self):
        if (value := self.worker.take_latest()) is not None:
            self.snapshot = value
            self._dirty = True
            if self.isVisible() and not self.window().isMinimized():
                self._paint_snapshot()

    def _failed(self, error):
        self._failure = error
        self.alert.set_message("Folder scan could not finish", error)
        self._paint_details()

    def _finished(self):
        self._take_latest()
        self.scope.setEnabled(True)
        self.browse_button.setEnabled(True)
        self.scan_button.setEnabled(True)
        self.scan_button.show()
        self.pause_button.hide()
        self.stop_button.hide()
        self.indicator.hide()
        self._paint_snapshot()
        self.worker.deleteLater()
        self.worker = None
        self.idle.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self._paint_snapshot()

    def _paint_snapshot(self):
        self._dirty = False
        value = self.snapshot
        if value is None:
            if self._failure:
                self.status.setText("Scan failed. Choose another location or try again.")
                self.empty.setText("No measured results are available.")
            return
        state = {
            "scanning": "Scanning",
            "paused": "Paused",
            "completed": "Complete",
            "partial": "Complete with omissions",
            "cancelled": "Stopped · incomplete results",
            "failed": "Failed · incomplete results",
        }[value.state]
        self.status.setText(
            f"{state} · {value.files:,} file{'s' if value.files != 1 else ''} · "
            f"{value.folders:,} folder{'s' if value.folders != 1 else ''} · {value.elapsed:.0f} s"
        )
        self.current.setPlainText(value.current)
        self.current.setVisible(bool(value.current) and value.state in ("scanning", "paused"))
        self.indicator.set_active(value.state == "scanning" and not self._paused)
        self.strip.show()
        prefix = "≥ " if value.state != "completed" else ""
        for cell, text in zip(
            self.strip.values,
            (
                prefix + size(value.allocated),
                prefix + size(value.logical),
                f"{value.files:,}",
                f"{value.folders:,}",
            ),
        ):
            cell.setText(text)
        selected = self.selected_path()
        scroll = self.table.verticalScrollBar().value()
        self.model.replace_rows(
            value.by_allocated if self.metric_selector.currentIndex() == 0 else value.by_logical
        )
        if selected and selected != self.selected_path():
            for index, row in enumerate(self.model.rows):
                if row.path == selected:
                    self.table.selectRow(index)
                    break
        self.table.verticalScrollBar().setValue(scroll)
        self.table.setFixedHeight(
            min(352, self.table.horizontalHeader().height() + 36 * len(self.model.rows) + 2)
        )
        self.table.setVisible(bool(self.model.rows))
        self.empty.setVisible(not self.model.rows)
        self.empty.setText(
            "Scan paused. Resume to continue measuring folders."
            if value.state == "paused"
            else "Scanning… Results appear as subfolders finish."
            if value.state == "scanning"
            else "No subfolders were measured. Files directly inside the scan location are included in the totals above."
        )
        self.export_button.setEnabled(bool(self.model.rows))
        if not self._failure and value.unmeasured and not value.files and not value.folders:
            self.alert.set_message(
                "Folder sizes are unavailable",
                "The scan locations could not be read. Choose an accessible folder. Original errors can be copied from Scan details.",
            )
        elif not self._failure and (value.skipped or value.unmeasured or value.state == "cancelled"):
            self.alert.set_message(
                "Some disk space has not been measured",
                f"{value.skipped:,} links, reparse points, offline entries or other mounts skipped; {value.unmeasured:,} entries could not be measured. Sizes marked ≥ are subtotals.",
                severity="warning",
            )
        elif not self._failure:
            self.alert.hide()
        self._selection_changed()
        self._paint_details()

    def _paint_details(self):
        value = self.snapshot
        text = "Size on disk uses file allocation, including compressed and sparse files. File size counts logical bytes at every path. Hard links occupy disk space once and are charged to the first path visited. Nested folder totals overlap.\n\nLinks, junctions, reparse points and offline files are skipped. Files are not opened for content; cloud files are not downloaded. Folder metadata, alternate data streams and shared extents are not included. These are measured file allocations, not a prediction of space freed by deleting a folder. Files may change during a scan."
        if value:
            text = (
                "Scan locations\n"
                + "\n".join(value.roots)
                + f"\n\n{value.duplicates:,} additional hard-link paths counted without duplicating allocation.\n\n"
                + text
            )
            if value.issues:
                text += "\n\nOriginal diagnostics (first 20)\n\n" + "\n\n".join(value.issues)
        if self._failure:
            text += "\n\nScan failure\n" + self._failure
        self.detail_text.setPlainText(text)

    def selected_path(self):
        index = self.table.currentIndex()
        return (
            self.model.rows[index.row()].path
            if index.isValid() and index.row() < len(self.model.rows)
            else ""
        )

    def _selection_changed(self, *args):
        path = self.selected_path()
        self.selected.setPlainText(path)
        self.selected.setVisible(bool(path))
        self.copy_button.setEnabled(bool(path))
        self.open_button.setEnabled(bool(path) and not self.demo)

    def copy_path(self):
        if path := self.selected_path():
            QApplication.clipboard().setText(path)

    def open_folder(self):
        if not self.demo and (path := self.selected_path()):
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
                self.alert.set_message("Folder could not be opened", path)

    def export(self):
        if self.snapshot is None or not self.model.rows:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export folder sizes", "weaselware-folders.csv", "CSV files (*.csv)"
        )
        if path:
            try:
                save_atomic(Path(path), usage_csv(self.snapshot, self.model.rows), csv_file=True)
            except OSError as error:
                self.alert.set_message("Folder report could not be saved", str(error))
