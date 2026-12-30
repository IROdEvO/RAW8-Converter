"""Shared progress panel for conversion and re-verification."""

from collections import deque
from datetime import datetime, timedelta
from math import ceil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout,
)

from .localization import display, tr
from .ui_text import bind


def duration(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def caption(name="hint"):
    text = QLabel(objectName=name)
    text.setTextFormat(Qt.PlainText)
    text.setWordWrap(True)
    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return text


def bar(name):
    widget = QProgressBar()
    bind(widget, name, "setAccessibleName")
    widget.setRange(0, 1000)
    widget.setTextVisible(False)
    widget.setFixedHeight(12)
    return widget


class Monitor(QFrame):
    def __init__(self):
        super().__init__(objectName="card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        self.title = caption("heading")
        self.overall = bar("monitor.overall")
        self.times = QHBoxLayout()
        self.values = []
        for name in ("monitor.elapsed", "monitor.left", "monitor.finish"):
            column = QVBoxLayout()
            column.setSpacing(3)
            column.addWidget(bind(QLabel(objectName="hint"), name))
            value = caption("heading")
            column.addWidget(value)
            self.values.append(value)
            self.times.addLayout(column, 1)
        self.folder = caption("accent")
        self.reading = caption("accent")
        self.stage = caption()
        self.current = bar("monitor.current")
        self.counts = caption()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        bind(self.log, "monitor.log", "setPlaceholderText")
        self.entries = deque(maxlen=1000)
        self.log.setMaximumBlockCount(1000)
        self.toggle = QPushButton(tr("monitor.hide"))
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.show_details)
        layout.addWidget(self.title)
        layout.addWidget(self.overall)
        layout.addLayout(self.times)
        layout.addWidget(self.reading)
        layout.addSpacing(10)
        layout.addWidget(self.folder)
        layout.addWidget(self.current)
        layout.addWidget(self.stage)
        controls = QHBoxLayout()
        controls.addWidget(self.counts, 1)
        controls.addWidget(self.toggle)
        layout.addLayout(controls)
        layout.addWidget(self.log, 1)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)
        self.clock = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().height() < 460
        self.layout().setSpacing(5 if compact else 12)
        vertical = 12 if compact else 22
        self.layout().setContentsMargins(24, vertical, 24, vertical)

    def show_details(self, hide):
        self.log.setVisible(not hide)
        self.toggle.setText(tr("monitor.show" if hide else "monitor.hide"))

    def begin(self, clock, *, auditing=False):
        self.clock = clock
        self.auditing = auditing
        self.fraction = 0
        self.seconds_left = None
        self.log.clear()
        self.entries.clear()
        self.show_details(self.toggle.isChecked())
        self.latest = None
        self.title.setText(tr("audit.start" if auditing else "monitor.start"))
        self.reading.setText(tr("monitor.speed"))
        for widget in (self.counts, self.folder, self.stage):
            widget.clear()
        for widget in (self.overall, self.current):
            widget.setValue(0)
        self.timer.start()
        self.tick()

    def pause(self, paused):
        self.clock.pause(paused)
        self.tick()

    def retranslate(self):
        self.show_details(self.toggle.isChecked())
        self.log.setPlainText("\n".join(map(display, self.entries)))
        if self.latest is None:
            self.title.setText(tr("audit.start" if self.auditing else "monitor.start"))
            self.reading.setText(tr("monitor.speed"))
        else:
            self.render_update(self.latest)
        self.tick()

    def receive(self, update):
        self.latest = update
        if update.detail:
            self.entries.append(update.detail)
            self.log.appendPlainText(display(update.detail))
        self.render_update(update)

    def render_update(self, update):
        self.fraction = update.overall
        self.seconds_left = update.seconds_left
        if not update.files_left:
            self.reading.setText(tr("monitor.noFiles"))
        elif update.read_seconds_left is None:
            self.reading.setText(tr("monitor.measuring", files=update.files_left))
        else:
            self.reading.setText(tr("monitor.read", files=update.files_left, rate=update.files_per_second,
                                    time=duration(ceil(update.read_seconds_left))))
        self.overall.setValue(int(update.overall * 1000))
        self.current.setValue(int(update.folder * 1000))
        title = "audit.overall" if self.auditing else "monitor.progress"
        self.title.setText(tr(title, percent=update.overall, current=update.position,
                              total=update.folders))
        self.folder.setText(f"{update.folder:.1%}    {update.name}")
        self.stage.setText(display(update.operation))
        if self.auditing:
            self.counts.setText(display(update.counts))
        else:
            self.counts.setText(tr("monitor.counts", saved=update.saved, skipped=update.skipped,
                                   failed=update.failed))
        if self.fraction >= 1:
            self.tick()

    def tick(self):
        elapsed = self.clock()
        self.values[0].setText(duration(elapsed))
        if self.clock.paused_at is not None:
            remaining, finish = tr("paused"), "—"
        elif self.fraction >= 1:
            remaining, finish = tr("audit.finishing" if self.auditing else "monitor.final"), "—"
        elif self.seconds_left is None or elapsed < 1:
            remaining, finish = tr("monitor.calc"), "—"
        else:
            seconds = max(1, ceil(self.seconds_left))
            estimate = datetime.now() + timedelta(seconds=seconds)
            remaining = duration(seconds)
            finish = estimate.strftime("%H:%M:%S" if seconds < 86400 else "%m-%d %H:%M")
        self.values[1].setText(remaining)
        self.values[2].setText(finish)

    def end(self):
        self.timer.stop()
        return duration(self.clock())
