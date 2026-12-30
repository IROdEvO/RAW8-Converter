"""Qt controls kept separate from file conversion."""

from threading import Event

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QThread, Signal, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from .jobs import Cancelled
from .localization import Message, diagnostic, tr

COLORS = ("#2865a4", "#007e73", "#7556ad", "#bc5c27", "#465c6c")


class Worker(QThread):
    message = Signal(object)
    result = Signal(object)
    error = Signal(object)

    def __init__(self, task):
        super().__init__()
        self.task = task
        self.running = Event()
        self.running.set()

    def check(self):
        while not self.running.wait(0.1):
            if self.isInterruptionRequested():
                raise Cancelled()
        if self.isInterruptionRequested():
            raise Cancelled()

    def run(self):
        try:
            self.result.emit(self.task(self.check, self.message.emit))
        except Cancelled:
            self.message.emit(Message("cancelled"))
        except Exception as exc:
            self.error.emit(diagnostic(exc))


class Choices(QAbstractTableModel):
    """Only render visible rows. Selection keys survive filtering and sorting."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.keys = []
        self.headers = ()
        self.checked = set()
        self.sort_col = 0
        self.reverse = False

    def show_rows(self, keys, headers, describe, checked):
        self.beginResetModel()
        self.keys, self.describe, self.checked = keys, describe, checked
        if self.headers != headers:
            self.sort_col, self.reverse = 0, False
        self.headers = headers
        self._order()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(self.headers[section])

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        key = self.keys[index.row()]
        if role == Qt.CheckStateRole and index.column() == 0:
            return Qt.Checked if key in self.checked else Qt.Unchecked
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return str(self.describe(key)[index.column()])

    def flags(self, index):
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return flags | Qt.ItemIsUserCheckable if index.column() == 0 else flags

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.CheckStateRole or index.column() != 0:
            return False
        key = self.keys[index.row()]
        if value in (Qt.Checked, Qt.Checked.value):
            self.checked.add(key)
        else:
            self.checked.discard(key)
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.changed.emit()
        return True

    def _order(self):
        self.keys.sort(key=lambda k: self.describe(k)[self.sort_col], reverse=self.reverse)

    def sort(self, column, order=Qt.AscendingOrder):
        if not 0 <= column < len(self.headers):
            return
        self.beginResetModel()
        self.sort_col, self.reverse = column, order == Qt.DescendingOrder
        self._order()
        self.endResetModel()


class Coverage(QWidget):
    def __init__(self):
        super().__init__()
        self.grids = {}
        self.setMinimumHeight(100)

    def show_plan(self, grids, plan):
        self.grids, self.plan = grids, plan
        self.setFixedHeight(max(100, 32 * len(grids) + 40))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#f2f7f9"))
        if not self.grids:
            p.setPen(QColor("#536a7b"))
            p.drawText(self.rect(), Qt.AlignCenter, tr("plot.empty"))
            return
        low = min(g[0] for g in self.grids.values())
        high = max(g[-1] for g in self.grids.values())
        width = self.width() - 26

        def x(value):
            return 13 + width * (value - low) / (high-low or 1)

        p.setPen(QColor("#506474"))
        p.drawText(12, self.height()-9, f"{low:.3f} nm")
        p.drawText(self.width()-100, self.height()-9, f"{high:.3f} nm")
        for i, (serial, grid) in enumerate(self.grids.items()):
            selected = self.plan.pixels[serial]
            y = 10 + 32*i
            color = QColor(COLORS[i % len(COLORS)])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#dbe5eb"))
            p.drawRoundedRect(QRectF(x(grid[0]), y, max(2, x(grid[-1])-x(grid[0])), 23), 4, 4)
            start, end = x(grid[selected.start]), x(grid[selected.stop-1])
            bar = QRectF(start, y, max(3, end-start), 23)
            p.setBrush(color)
            p.drawRoundedRect(bar, 4, 4)
            if bar.width() > p.fontMetrics().horizontalAdvance(serial)+8:
                p.setPen(Qt.white)
                p.drawText(bar, Qt.AlignCenter, serial)
        p.setPen(QPen(QColor("#ad501d"), 2, Qt.DashLine))
        for value in self.plan.cuts.values():
            p.drawLine(round(x(value)), 5, round(x(value)), self.height()-26)


def report_dialog(parent, title, report, confirm=False, *, reverify=False):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(750, 540)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(title, objectName="heading"))
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlainText(report)
    layout.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok if confirm
                               else QDialogButtonBox.Close)
    if confirm:
        buttons.button(QDialogButtonBox.Ok).setText(tr("review.convert"))
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText(tr("review.back"))
        buttons.accepted.connect(dialog.accept)
    else:
        buttons.button(QDialogButtonBox.Close).setText(tr("close"))
    buttons.rejected.connect(dialog.reject)
    if reverify:
        footer = QHBoxLayout()
        audit = QPushButton(tr("audit.button"), objectName="reverify")
        audit.setToolTip(tr("audit.tip"))
        audit.setAutoDefault(False)
        audit.clicked.connect(dialog.accept)
        footer.addWidget(audit)
        footer.addStretch()
        footer.addWidget(buttons)
        layout.addLayout(footer)
        buttons.button(QDialogButtonBox.Close).setDefault(True)
    else:
        layout.addWidget(buttons)
    try:
        return dialog.exec() == QDialog.Accepted
    finally:
        dialog.deleteLater()


def spectrum_dialog(parent, run, number, plan):
    dialog = QDialog(parent)
    try:
        _show_spectrum(dialog, run, number, plan)
    finally:
        dialog.deleteLater()


def _show_spectrum(dialog, run, number, plan):
    import pyqtgraph as pg
    from .reader import read_raw8

    dialog.setWindowTitle(tr("plot.title", folder=run.folder.name, number=number))
    dialog.resize(940, 530)
    layout = QVBoxLayout(dialog)
    plot = pg.PlotWidget(parent=dialog, background="white")
    plot.setLabel("bottom", tr("plot.wave"), units="nm")
    plot.setLabel("left", tr("plot.intensity"))
    plot.showGrid(x=True, y=True, alpha=0.15)
    plot.addLegend()
    plotted = []
    for i, serial in enumerate(sorted(plan.pixels, key=lambda s: run.grids[s][0])):
        path = run.files[serial].get(number)
        if not path:
            continue
        scan = read_raw8(path, run.folder)
        if scan.wavelengths != run.grids[serial]:
            raise ValueError(tr("plot.changed"))
        keep = plan.pixels[serial]
        xs, ys = scan.wavelengths, scan.intensities
        plot.plot(list(xs), list(ys), pen=pg.mkPen("#c5ced6", width=1))
        plot.plot(list(xs[keep.start:keep.stop]), list(ys[keep.start:keep.stop]),
                  pen=pg.mkPen(COLORS[i % len(COLORS)], width=1.5), name=serial)
        plotted.append(serial)
    if not plotted:
        raise ValueError(tr("plot.missing"))
    for value in plan.cuts.values():
        plot.addItem(pg.InfiniteLine(pos=value, angle=90, pen=pg.mkPen("#ba501b", style=Qt.DashLine)))
    layout.addWidget(plot)
    layout.addWidget(QLabel(tr("plot.tip")))
    dialog.exec()
