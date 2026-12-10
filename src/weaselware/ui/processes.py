from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..formatting import percent, size
from ..models import ProcessSample
from .components import label
from .icons import icon
from .theme import AMBER, MUTED, RED

COLUMNS = ("Process", "PID", "CPU", "Memory (RSS)", "I/O read", "I/O write", "Total I/O", "Threads")
COLUMN_HELP = (
    "Double-click or press Enter for executable path, command line and process details.",
    "Operating-system process identifier.",
    "Share of total CPU capacity, normalized across all logical cores.",
    "Resident working set. Shared pages may appear in multiple processes.",
    "Process-wide read rate. May include cached, network and device I/O; not a selected-drive measurement.",
    "Process-wide write rate. May include cached, network and device I/O; not a selected-drive measurement.",
    "Read plus write I/O across all devices. Does not prove physical-disk or file attribution.",
    "Number of operating-system threads in this process.",
)


class ProcessModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.processes: tuple[ProcessSample, ...] = ()
        self.sort_column = 6
        self.sort_order = Qt.SortOrder.DescendingOrder

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.processes)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section]
            if role == Qt.ItemDataRole.ToolTipRole:
                return COLUMN_HELP[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.processes):
            return None
        process, column = self.processes[index.row()], index.column()
        values = (
            process.name,
            process.pid,
            process.cpu,
            process.memory,
            process.read_bps,
            process.write_bps,
            process.io_bps,
            process.threads,
        )
        if role == Qt.ItemDataRole.UserRole:
            return values[column] if values[column] is not None else -1
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 2:
                return percent(process.cpu)
            if column in (3, 4, 5, 6):
                return size(values[column], rate=column != 3)
            return str(values[column]) if values[column] is not None else "—"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(
                Qt.AlignmentFlag.AlignVCenter
                | (Qt.AlignmentFlag.AlignLeft if column == 0 else Qt.AlignmentFlag.AlignRight)
            )
        if role == Qt.ItemDataRole.ForegroundRole:
            if values[column] is None:
                return QColor(MUTED)
            if column == 2 and process.cpu is not None and process.cpu >= 20:
                return QColor(RED)
            if column in (4, 5, 6) and isinstance(values[column], (int, float)) and values[column] > 1024**2:
                return QColor(AMBER)
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{process.name}\nPID {process.pid}\n{process.path or 'Executable path unavailable'}\nDouble-click for details"
        return None

    def _ordered(self, processes: tuple[ProcessSample, ...]) -> tuple[ProcessSample, ...]:
        def key(process):
            value = (
                process.name.casefold(),
                process.pid,
                process.cpu,
                process.memory,
                process.read_bps,
                process.write_bps,
                process.io_bps,
                process.threads,
            )[self.sort_column]
            return value if value is not None else -1

        return tuple(sorted(processes, key=key, reverse=self.sort_order == Qt.SortOrder.DescendingOrder))

    def update_processes(self, processes: tuple[ProcessSample, ...]) -> None:
        self.beginResetModel()
        self.processes = self._ordered(processes)
        self.endResetModel()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sort_column, self.sort_order = column, order
        self.layoutAboutToBeChanged.emit()
        previous = self.persistentIndexList()
        identities = [self.processes[index.row()].identity for index in previous]
        self.processes = self._ordered(self.processes)
        positions = {process.identity: row for row, process in enumerate(self.processes)}
        self.changePersistentIndexList(
            previous,
            [
                self.index(positions[identity], index.column())
                for identity, index in zip(identities, previous)
            ],
        )
        self.layoutChanged.emit()


class ProcessFilter(QSortFilterProxyModel):
    query = ""

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        # Sorting Python records once avoids thousands of Qt/Python comparator calls.
        if column >= 0:
            self.sourceModel().sort(column, order)

    def filterAcceptsRow(self, row, parent) -> bool:
        query = self.query
        if not query:
            return True
        source = self.sourceModel()
        process = source.processes[row]
        return query in f"{process.name} {process.pid} {process.path} {process.user}".casefold()


class ProcessTable(QWidget):
    activated = Signal(object)

    def __init__(self, *, title: str = "Processes", compact: bool = False, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.heading = label(title, "sectionTitle")
        top.addWidget(self.heading)
        self.count = label("", "muted")
        top.addWidget(self.count)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, PID or path…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(300)
        top.addWidget(self.search)
        layout.addLayout(top)
        self.model = ProcessModel(self)
        self.proxy = ProcessFilter(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(6, Qt.SortOrder.DescendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(39)
        self.table.horizontalHeader().setMinimumSectionSize(55)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((250, 70, 80, 120, 110, 110, 110, 75)):
            self.table.setColumnWidth(column, width)
        self.table.setMinimumHeight(235 if compact else 320)
        if compact:
            self.table.setColumnHidden(7, True)
        self.table.activated.connect(self._activate)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.table, 1)
        self.empty = label("Waiting for the first process sample…", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty)
        self.note = label(
            "I/O includes all disks, cached and network activity.  — = unavailable.", "muted", wrap=True
        )
        self.note.setToolTip(
            "Process I/O is system-wide and may include cached, network and device I/O on Windows. "
            "It is not a physical-disk or file attribution. CPU is normalized to total CPU capacity. "
            "Protected processes may require administrator access.  — = unavailable / warming up."
        )
        self.note.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.note)

    def _filter(self, text: str) -> None:
        # Fixed string search: brackets, slashes, etc. must not become regex syntax.
        self.proxy.query = text.casefold()
        self.proxy.setFilterFixedString(text)
        self._empty_state()

    def _empty_state(self) -> None:
        count = self.proxy.rowCount()
        self.count.setText(f"{count} / {len(self.model.processes)}" if self.search.text() else str(count))
        self.empty.setVisible(count == 0)
        self.empty.setText("No matching processes" if self.search.text() else "No processes available")

    def _activate(self, index: QModelIndex) -> None:
        source = self.proxy.mapToSource(index)
        if source.isValid():
            self.activated.emit(self.model.processes[source.row()])

    def update_processes(self, processes: tuple[ProcessSample, ...]) -> None:
        selected = self.table.selectionModel().selectedRows()
        identity = None
        if selected:
            index = self.proxy.mapToSource(selected[0])
            identity = self.model.processes[index.row()].identity
        scroll = self.table.verticalScrollBar().value()
        self.model.update_processes(processes)
        if identity:
            for row, process in enumerate(self.model.processes):
                if process.identity == identity:
                    proxy_index = self.proxy.mapFromSource(self.model.index(row, 0))
                    if proxy_index.isValid():
                        self.table.selectRow(proxy_index.row())
                    break
        self.table.verticalScrollBar().setValue(scroll)
        self._empty_state()
