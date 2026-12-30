"""RAW8 Converter desktop window. No conversion happens before explicit review."""

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QSlider, QTableView, QTabBar, QVBoxLayout, QWidget,
)

from . import APP_NAME, __author__, __version__
from .destination import NAMING, ORGANIZATION, output_paths
from .folder_picker import FolderPicker
from .localization import LANGUAGES, display, set_language, tr
from .ui_text import bind, refresh_text, update_qt_language
from .monitor import Monitor
from .progress import ActiveClock
from .jobs import Settings, convert, detector_differences, prepare
from .merger import METHODS, overlaps, plan_pixels
from .reader import discover_selected, input_scope
from .recheck import receipt, recheck
from .audit_dialog import show_audit
from .widgets import COLORS, Choices, Coverage, Worker, report_dialog, spectrum_dialog


def label(text="", name="hint"):
    view = QLabel(text, objectName=name)
    view.setTextFormat(Qt.PlainText)
    view.setWordWrap(True)
    return view


def caption(key, name="hint", **values):
    return bind(label("", name), key, **values)


def card(title):
    frame = QFrame(objectName="card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(10)
    layout.addWidget(caption(title, "heading"))
    return frame, layout


def row(*widgets):
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return holder


def tabs(*titles):
    bar = QTabBar()
    bar.setExpanding(True)
    for title in titles:
        bind(bar, title, "setTabText", bar.addTab(""))
    return bar


def button(text, callback, name=""):
    btn = bind(QPushButton(objectName=name), text)
    btn.clicked.connect(lambda: callback())
    return btn


def app_logo(window, size):
    logo = QLabel()
    logo.setFixedSize(size, size)
    logo.setPixmap(window.windowIcon().pixmap(logo.size(), window.devicePixelRatioF()))
    return logo


class AboutDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        bind(self, "about.title", "setWindowTitle", name=APP_NAME)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(14)
        panel = QFrame(objectName="card")
        body = QVBoxLayout(panel)
        body.setContentsMargins(24, 24, 24, 24)
        body.setSpacing(14)
        identity = QVBoxLayout()
        identity.setSpacing(3)
        identity.addWidget(label(APP_NAME, "title"))
        identity.addWidget(caption("about.version", "accent", version=__version__))
        heading = QHBoxLayout()
        heading.setSpacing(16)
        heading.addWidget(app_logo(parent, 72))
        heading.addLayout(identity, 1)
        body.addLayout(heading)
        body.addWidget(caption("about.body", "description"))
        rule = QFrame()
        rule.setFrameShape(QFrame.HLine)
        rule.setFixedHeight(1)
        body.addWidget(rule)
        author = label(__author__, "accent")
        author.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(row(caption("about.author"), author, None))
        body.addWidget(caption("about.local"))
        layout.addWidget(panel)
        close = button("close", self.accept, "primary")
        close.setDefault(True)
        layout.addWidget(row(None, close))
        self.resize(460, self.layout().heightForWidth(460))


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.preferences = QSettings("Asiri Iroshan", APP_NAME)
        code = set_language(self.preferences.value("language", "en", type=str))
        update_qt_language(code)
        self.setWindowTitle(APP_NAME)
        self.resize(1160, 850)
        self.setMinimumSize(630, 520)
        self.root = self.destination = None
        self.input_folders = ()
        self.runs = []
        self.checked = set()
        self.edits = {}
        self.detector_gaps = {}
        self.worker = None
        self.receipts = ()
        self.preview_plan = None
        self.preview_run = None
        host = QWidget()
        self.setCentralWidget(host)
        outer = QVBoxLayout(host)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(10)
        self.about_dialog = None
        self.language = bind(QComboBox(), "app.language", "setAccessibleName")
        for language, title in LANGUAGES.items():
            self.language.addItem(title, language)
        self.language.setCurrentIndex(self.language.findData(code))
        self.language.currentIndexChanged.connect(self.change_language)
        self.tagline = caption("app.tag", "accent")
        header = row(app_logo(self, 36), label(APP_NAME, "title"), None, self.tagline,
                     self.language, button("app.about", self.show_about))
        outer.addWidget(header)
        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QFrame.NoFrame)
        self.content = QWidget()
        self.panels = QBoxLayout(QBoxLayout.TopToBottom, self.content)
        self.panels.setContentsMargins(0, 0, 5, 0)
        self.panels.setSpacing(14)
        self.columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.columns.setSpacing(14)
        self.columns.addWidget(self.input_panel(), 1)
        self.columns.addWidget(self.channel_panel(), 1)
        self.panels.addLayout(self.columns, 1)
        self.panels.addWidget(self.save_panel())
        self.arrange_panels(self.size())
        self.scroller.setWidget(self.content)
        outer.addWidget(self.scroller, 1)
        self.monitor = Monitor()
        self.monitor.hide()
        outer.addWidget(self.monitor, 1)
        self.pause_button = button("pause", self.toggle_pause)
        self.pause_button.hide()
        self.status = label("", "status")
        self.cancel = button("cancel", self.interrupt)
        self.cancel.hide()
        self.review = button("review.button", self.review_plan, "primary")
        footer = row(self.status, self.pause_button, self.cancel, self.review)
        footer.layout().setStretch(0, 1)
        footer.setObjectName("footer")
        footer.setAttribute(Qt.WA_StyledBackground, True)
        footer.layout().setContentsMargins(14, 10, 14, 10)
        outer.addWidget(footer)
        self.connect_controls()
        self.rebuild()

    def change_language(self):
        code = set_language(self.language.currentData())
        update_qt_language(code)
        self.preferences.setValue("language", code)
        self.language.setCurrentIndex(self.language.findData(code))
        refresh_text(self)
        self.show_input_path()
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(self.model.headers) - 1)
        self.table.viewport().update()
        self.chart.update()
        if self.worker and self.monitored:
            self.monitor.retranslate()
        elif self.timer.isActive():
            self.rebuild()
        else:
            self.update_state()
        if self.worker:
            self.worker_status()

    def show_input_path(self):
        if len(self.input_folders) == 1:
            self.path.setText(str(self.root))
        elif self.input_folders:
            names = ", ".join(p.name for p in self.input_folders)
            self.path.setText(tr("input.paths", count=len(self.input_folders), names=names))
            self.path.setCursorPosition(0)
        self.path.setToolTip("\n".join(str(p) for p in self.input_folders))

    def show_about(self):
        if self.about_dialog is None:
            self.about_dialog = AboutDialog(self)
        self.about_dialog.show()
        self.about_dialog.raise_()
        self.about_dialog.activateWindow()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "save_options"):
            self.arrange_panels(event.size())

    def arrange_panels(self, size):
        """Reflow the existing cards without disturbing focus, selections or the footer."""
        width = size.width()
        self.tagline.setVisible(width >= 750)
        portrait = width < 1020 or size.height() > width
        wide = not portrait and width >= 1360
        compact_save = wide or width < 800
        across, down = QBoxLayout.LeftToRight, QBoxLayout.TopToBottom

        # In wide mode the first two cards share 70% of the row. In the
        # intermediate layout the save panel uses its natural height below them.
        self.panels.setDirection(across if wide else down)
        self.panels.setStretch(0, 7 if wide else 1)
        self.panels.setStretch(1, 3 if wide else 0)
        self.columns.setDirection(down if portrait else across)
        self.save_groups.setDirection(down if compact_save else across)
        self.save_destination.setDirection(down if compact_save else across)
        self.save_options.setDirection(down if compact_save else across)

    def input_panel(self):
        box, layout = card("input.title")
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        bind(self.path, "input.hint", "setPlaceholderText")
        browse = button("browse", self.browse)
        bind(browse, "input.multi", "setToolTip")
        layout.addWidget(row(self.path, browse, button("input.rescan", self.refresh)))
        self.info = label()
        layout.addWidget(self.info)
        layout.addWidget(caption("input.batchHelp"))
        self.detector_warning = label("", "warning")
        layout.addWidget(self.detector_warning)
        self.search = bind(QLineEdit(), "input.filter", "setPlaceholderText")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.model = Choices()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setSortingEnabled(True)
        self.table.setMinimumHeight(170)
        layout.addWidget(self.table, 1)
        self.selection_info = label("", "accent")
        layout.addWidget(row(button("input.select", lambda: self.mark("add")),
                             button("input.deselect", lambda: self.mark("remove")),
                             button("input.clear", lambda: self.mark("clear")), None))
        layout.addWidget(self.selection_info)
        return box

    def save_panel(self):
        box, layout = card("save.title")
        self.excel = QCheckBox("Excel (.xlsx)")
        self.excel.setChecked(True)
        self.csv = QCheckBox("CSV (.csv)")
        self.ava = bind(QCheckBox(), "layout.avasoft")
        self.ava.setChecked(True)
        bind(self.ava, "save.avaHelp", "setToolTip")
        self.analysis = bind(QCheckBox(), "layout.analysis")
        bind(self.analysis, "save.analysisHelp", "setToolTip")
        self.organization = QComboBox()
        bind(self.organization, "save.structure", "setAccessibleName")
        for key in ORGANIZATION:
            self.organization.addItem("", key)
            bind(self.organization, "save." + key, "setItemText", self.organization.count() - 1)
        self.keep_folder = bind(QCheckBox(), "save.keep")
        bind(self.keep_folder, "save.keepHelp", "setToolTip")
        self.naming = QComboBox()
        bind(self.naming, "save.naming", "setAccessibleName")
        for key in NAMING:
            self.naming.addItem("", key)
            bind(self.naming, "save.naming." + key, "setItemText", self.naming.count() - 1)
        self.naming_help = label()
        self.save_groups = QBoxLayout(QBoxLayout.LeftToRight)
        self.save_groups.setSpacing(14)
        for heading, first, second in (
                ("save.format", self.excel, self.csv),
                ("save.layout", self.ava, self.analysis),
                ("save.structure", self.organization, self.keep_folder)):
            group = QVBoxLayout()
            group.setSpacing(6)
            group.addWidget(caption(heading, "accent"))
            group.addWidget(first)
            if first is self.ava:
                group.addWidget(caption("save.avaHelp"))
            group.addWidget(second)
            if second is self.keep_folder:
                group.addWidget(caption("save.naming", "accent"))
                group.addWidget(self.naming)
                group.addWidget(self.naming_help)
            if second is self.analysis:
                group.addWidget(caption("save.analysisHelp"))
            group.addStretch()
            self.save_groups.addLayout(group, 3 if first is self.organization else 2)
        layout.addLayout(self.save_groups)
        self.dest_label = QLineEdit()
        self.dest_label.setReadOnly(True)
        bind(self.dest_label, "save.default", "setPlaceholderText")
        bind(self.dest_label, "save.destination", "setAccessibleName")
        self.save_destination = QBoxLayout(QBoxLayout.LeftToRight)
        self.save_destination.addWidget(row(caption("save.destination", "accent"), self.dest_label))
        self.save_destination.addWidget(row(button("browse", self.choose_destination),
                                            button("save.default", self.default_destination)))
        layout.addLayout(self.save_destination)
        self.index_csv = bind(QCheckBox(), "save.index")
        bind(self.index_csv, "save.indexHelp", "setToolTip")
        self.save_options = QBoxLayout(QBoxLayout.LeftToRight)
        self.save_options.addWidget(self.index_csv)
        self.save_options.addWidget(caption("save.skip"))
        layout.addLayout(self.save_options)
        self.reverify = button("audit.button", self.audit_saved, "reverify")
        self.reverify.setEnabled(False)
        bind(self.reverify, "audit.tip", "setToolTip")
        layout.addWidget(self.reverify)
        self.example_path = label()
        self.example_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.example_path.setMinimumWidth(1)
        layout.addWidget(self.example_path)
        layout.addStretch(1)
        return box

    def channel_panel(self):
        box, layout = card("channel.title")
        self.arrange = tabs("method.separate", "channel.merge")
        layout.addWidget(self.arrange)
        self.layout_note = label()
        layout.addWidget(self.layout_note)
        self.example = QComboBox()
        self.example.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.example.setMinimumContentsLength(16)
        self.example_row = row(caption("channel.example"), self.example)
        self.example_row.layout().setStretch(1, 1)
        layout.addWidget(self.example_row)
        self.chart = Coverage()
        layout.addWidget(self.chart)
        self.details = QVBoxLayout()
        layout.addLayout(self.details)
        self.method = QComboBox()
        bind(self.method, "channel.overlap", "setAccessibleName")
        for key in METHODS:
            self.method.addItem("", key)
            bind(self.method, "method." + key, "setItemText", self.method.count() - 1)
        layout.addWidget(self.method)
        self.method_help = label()
        layout.addWidget(self.method_help)
        self.cuts = QVBoxLayout()
        layout.addLayout(self.cuts)
        self.reset = button("channel.reset", self.reset_cuts)
        layout.addWidget(self.reset)
        self.exclude = bind(QCheckBox(), "channel.exclude")
        layout.addWidget(self.exclude)
        self.notes = label("", "warning")
        layout.addWidget(self.notes)
        layout.addStretch()
        self.spectrum_id = QLineEdit()
        bind(self.spectrum_id, "channel.previewID", "setPlaceholderText")
        self.plot = button("channel.preview", self.plot_scan)
        layout.addWidget(row(caption("channel.previewID"), self.spectrum_id, self.plot))
        layout.addWidget(caption("channel.note"))
        return box

    def connect_controls(self):
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.rebuild)
        self.search.textChanged.connect(lambda: self.timer.start(180))
        self.model.changed.connect(self.update_state)
        self.example.currentIndexChanged.connect(self.redraw)
        for control in (self.excel, self.csv, self.ava, self.analysis, self.exclude,
                        self.keep_folder, self.index_csv):
            control.toggled.connect(self.update_state)
        self.organization.currentIndexChanged.connect(self.update_state)
        self.naming.currentIndexChanged.connect(self.update_naming)
        self.arrange.currentChanged.connect(self.update_state)
        self.method.currentIndexChanged.connect(self.update_state)

    def update_naming(self):
        self.naming_help.setText(tr("save.namingHelp." + self.naming.currentData()))
        if self.preview_plan is not None:
            self.summary("")

    def relative(self, run):
        return str(run.folder.relative_to(self.root)) if run.folder != self.root else f".  ({run.folder.name})"

    def browse(self):
        picker = FolderPicker(self, self.input_folders)
        if picker.exec() and picker.chosen:
            self.index(picker.chosen)
        picker.deleteLater()

    def refresh(self):
        if self.input_folders:
            self.index(self.input_folders)

    def index(self, folders):
        root, roots = input_scope(folders)
        same = roots == self.input_folders

        def done(result):
            runs, warnings = result
            old = self.checked
            if not same:
                self.receipts = ()
                self.reverify.setEnabled(False)
                self.edits.clear()
                self.destination = None
            self.root, self.input_folders, self.runs = root, roots, runs
            self.show_input_path()
            self.checked = {r.folder for r in runs if not r.error and (not same or r.folder in old)}
            self.search.clear()
            self.rebuild()
            problems = warnings + [f"{run.folder} — {display(run.error)}" for run in runs if run.error]
            if problems:
                report_dialog(self, tr("input.issues"), "\n".join(map(display, problems)))
            elif not runs:
                QMessageBox.information(self, tr("input.none"), tr("input.noFiles"))

        self.start(lambda check, progress: discover_selected(roots, check, progress), done)

    def describe_folder(self, path):
        run = self.by_path[path]
        issues = []
        if path in self.detector_gaps:
            issues.append(tr("table.detectors"))
        if run.incomplete:
            issues.append(tr("table.gaps", count=len(run.incomplete)))
        status = display(run.error) or " · ".join(issues) or tr("table.complete")
        return self.relative(run), run.count, len(run.ids), len(run.files), status

    def rebuild(self):
        self.timer.stop()
        self.by_path = {run.folder: run for run in self.runs}
        query = self.search.text().strip().casefold()
        keys = [r.folder for r in self.runs if query in self.relative(r).casefold()]
        headers = ("table.folder", "table.files", "table.scans", "table.channels", "table.status")
        if not self.model.headers:
            self.table.horizontalHeader().setSortIndicator(0, Qt.AscendingOrder)
        self.model.show_rows(keys, headers, self.describe_folder, self.checked)
        for i, width in enumerate((165, 68, 74, 90, 155)):
            self.table.setColumnWidth(i, width)
        self.update_state()

    def mark(self, operation):
        if self.timer.isActive():
            self.rebuild()
        if operation == "clear":
            self.checked.clear()
        elif operation == "remove":
            self.checked.difference_update(self.model.keys)
        else:
            self.checked.update(k for k in self.model.keys if not self.by_path[k].error)
        self.rebuild()

    def choose_destination(self):
        chosen = QFileDialog.getExistingDirectory(self, tr("save.destination"), str(self.destination or self.root or ""))
        if chosen:
            self.destination = Path(chosen)
            self.update_state()
            return True
        return False

    def resolve_conflict(self, message):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr("review.error"))
        dialog.setIcon(QMessageBox.Warning)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(display(message))
        choose = dialog.addButton(tr("save.changeDestination"), QMessageBox.AcceptRole)
        dialog.addButton(tr("review.back"), QMessageBox.RejectRole)
        dialog.exec()
        retry = dialog.clickedButton() == choose
        dialog.deleteLater()
        if retry and self.choose_destination():
            self.review_plan()

    def default_destination(self):
        self.destination = None
        self.update_state()

    def targets(self):
        return [r for r in self.runs if r.folder in self.checked]

    def formats(self):
        kinds = tuple(kind for kind, control in (("xlsx", self.excel), ("csv", self.csv))
                      if control.isChecked())
        if not kinds:
            raise ValueError(tr("error.format"))
        return kinds

    def layouts(self):
        layouts = tuple(kind for kind, control in (("avasoft", self.ava), ("analysis", self.analysis))
                        if control.isChecked())
        if not layouts:
            raise ValueError(tr("error.layout"))
        return layouts

    def settings(self):
        return Settings(
            destination=self.destination_path(), formats=self.formats(), layouts=self.layouts(),
            method=self.arrangement(), exclude=self.exclude.isChecked(),
            manual=self.manual.copy(), manual_grids=self.grid, source_root=self.root,
            organization=self.organization.currentData(), keep_folder=self.keep_folder.isChecked(),
            index=self.index_csv.isChecked(), naming=self.naming.currentData(),
        )

    def arrangement(self):
        if not self.arrange.currentIndex():
            return "separate"
        return self.method.currentData()

    def destination_path(self):
        return self.destination or self.root

    def update_state(self):
        self.keep_folder.setVisible(self.organization.currentData() == "mirror")
        self.naming_help.setText(tr("save.namingHelp." + self.naming.currentData()))
        self.info.setText(tr("input.stats", count=len(self.runs), files=sum(r.count for r in self.runs)))
        targets = self.targets()
        differences = detector_differences(targets)
        if differences != self.detector_gaps:
            self.detector_gaps = differences
            if self.model.keys:
                col = self.model.columnCount() - 1
                self.model.dataChanged.emit(self.model.index(0, col),
                                            self.model.index(len(self.model.keys) - 1, col),
                                            [Qt.DisplayRole, Qt.ToolTipRole])
        self.detector_warning.setVisible(bool(differences))
        self.detector_warning.setText(tr("job.detectorWarning", count=len(differences))
                                      if differences else "")
        self.dest_label.setText(str(self.destination_path() or ""))
        self.dest_label.setToolTip(str(self.destination_path() or ""))
        hidden = len(self.checked) - sum(k in self.checked for k in self.model.keys)
        counts = tr("input.matches", matches=len(self.model.keys), selected=len(self.checked))
        if hidden:
            counts += "   ·   " + tr("input.hidden", count=hidden)
        self.selection_info.setText(counts)
        previous = self.example.currentData()
        self.example.blockSignals(True)
        self.example.clear()
        selected_index = 0
        for i, run in enumerate(targets):
            self.example.addItem(self.relative(run), str(run.folder))
            if str(run.folder) == previous:
                selected_index = i
        self.example.setCurrentIndex(selected_index if targets else -1)
        self.example.blockSignals(False)
        self.example_row.setVisible(len(targets) > 1)
        self.redraw()

    def redraw(self):
        targets = self.targets()
        i = self.example.currentIndex()
        run = targets[i] if 0 <= i < len(targets) else None
        method = self.arrangement()
        merged = method != "separate"
        self.method.setVisible(merged)
        self.method_help.setVisible(merged)
        self.method_help.setText(tr("help." + method) if merged else "")
        self.exclude.setVisible(merged)
        self.layout_note.setText(tr("channel.merged" if merged else "channel.separate"))
        if run is not self.preview_run:
            self.spectrum_id.setText(str(run.ids[0]) if run and run.ids else "")
        self.preview_run = run
        clear(self.cuts)
        self.manual = {}
        self.grid = {}
        self.manual_key = None
        self.cut_error = ""
        if run and not run.error:
            self.grid = dict(sorted(run.grids.items(), key=lambda item: item[1][0]))
            if method == "manual":
                try:
                    # Same input scope and exact calibration, including every native
                    # pixel. Matching overlap endpoints alone are insufficient.
                    self.manual_key = tuple(sorted(run.grids.items()))
                    joins, _ = overlaps(self.grid)
                    for join in joins:
                        self.join_control(join)
                except ValueError as exc:
                    self.cut_error = display(exc)
        self.reset.setVisible(bool(self.manual))
        self.draw_plan()

    def join_control(self, join):
        key = self.manual_key
        preset, value = self.edits.get(key, {}).get(join, ("custom", join.midpoint))
        self.manual[join] = value if preset == "custom" else preset
        pair = f"{join.left} / {join.right}"
        selector = QComboBox()
        selector.setAccessibleName(tr("cut.rule", pair=pair))
        selector.addItem(tr("cut.custom" if join.low < join.high else "cut.shared"), "custom")
        for name in ("next", "previous"):
            selector.addItem(tr("method." + name), name)
        selector.setCurrentIndex(selector.findData(preset))
        self.cuts.addWidget(row(label(f"{pair}    {join.low:.3f}–{join.high:.3f} nm", "accent"),
                                selector))
        spin = QDoubleSpinBox()
        spin.setAccessibleName(tr("cut.value", pair=pair))
        spin.setDecimals(9)
        spin.setRange(join.low, join.high)
        spin.setSingleStep(0.001)
        spin.setSuffix(" nm")
        spin.setValue(value)
        spin.setKeyboardTracking(False)
        slider = QSlider(Qt.Horizontal)
        slider.setAccessibleName(tr("cut.value", pair=pair))
        slider.setRange(0, 10000)
        width = join.high - join.low
        if width:
            slider.setValue(round((value - join.low) * 10000 / width))
        editor = row(slider, spin)
        self.cuts.addWidget(editor)
        editor.setVisible(preset == "custom" and width > 0)

        def choose():
            rule = selector.currentData()
            self.edits.setdefault(key, {})[join] = (rule, value)
            self.manual[join] = value if rule == "custom" else rule
            editor.setVisible(rule == "custom" and width > 0)
            self.draw_plan()

        def update(new):
            nonlocal value
            if not width:
                return
            if new == spin.minimum():
                value = join.low
            elif new == spin.maximum():
                value = join.high
            else:
                value = min(join.high, max(join.low, new))
            slider.blockSignals(True)
            slider.setValue(round((value - join.low) * 10000 / width))
            slider.blockSignals(False)
            choose()

        selector.currentIndexChanged.connect(choose)
        slider.valueChanged.connect(lambda pos: spin.setValue(join.low + pos * width / 10000))
        spin.valueChanged.connect(update)

    def reset_cuts(self):
        if self.manual_key is not None:
            self.edits[self.manual_key] = {}
        self.redraw()

    def draw_plan(self):
        clear(self.details)
        self.preview_plan = None
        error = self.cut_error
        if self.grid and not error:
            try:
                self.preview_plan = plan_pixels(self.grid, self.arrangement(), self.manual)
            except ValueError as exc:
                error = display(exc)
        self.plot.setEnabled(self.preview_plan is not None)
        if self.preview_plan:
            self.chart.show_plan(self.grid, self.preview_plan)
            for i, (s, grid) in enumerate(self.grid.items()):
                keep = self.preview_plan.pixels[s]
                detail = label(tr("cut.pixels", serial=s, start=grid[keep.start],
                                  end=grid[keep.stop-1], kept=len(keep), removed=len(grid)-len(keep)))
                detail.setStyleSheet(f"color: {COLORS[i % len(COLORS)]}")
                self.details.addWidget(detail)
            for join, cut in self.preview_plan.cuts.items():
                left, right = join.left, join.right
                a, b = self.preview_plan.pixels[left], self.preview_plan.pixels[right]
                self.details.addWidget(label(tr("cut.boundary", left=left, right=right, cut=cut), "accent"))
                self.details.addWidget(label(tr(
                    "cut.points", last=self.grid[left][a.stop - 1], first=self.grid[right][b.start],
                    removed=len(self.grid[left]) - a.stop + b.start)))
            messages = [display(note) for note in self.preview_plan.notes]
            if self.manual and self.manual_key not in self.edits and any(self.edits.values()):
                messages.append(tr("cut.differentGrid"))
            if self.arrangement() == "manual" and len(self.targets()) > 1:
                messages.append(tr("cut.all"))
            if self.preview_run.incomplete:
                messages.append(tr("cut.gaps", count=len(self.preview_run.incomplete)))
            self.notes.setText("\n".join(messages))
        else:
            self.chart.show_plan({}, None)
            self.notes.setText(error or (display(self.preview_run.error) if self.preview_run else ""))
        self.summary(error)

    def summary(self, error):
        self.review.setEnabled(False)
        self.example_path.clear()
        self.example_path.setToolTip("")
        targets = self.targets()
        try:
            if not self.root:
                raise ValueError(tr("error.folder"))
            if not targets:
                raise ValueError(tr("error.target"))
            if error:
                raise ValueError(error)
            if any(r.error for r in targets):
                raise ValueError(tr("error.deselect"))
            options = self.settings()
            example = None
            count = books = csv_count = 0
            merged = options.method != "separate"
            for run in targets:
                scans = len(run.ids)
                if merged and options.exclude:
                    scans -= len(run.incomplete)
                if not scans:
                    continue
                count += scans
                serials = (None,) if merged else run.files
                if example is None:
                    example = next(output_paths(run.folder, serials, options)).path
                if "xlsx" in options.formats:
                    books += len(options.layouts)
                if "csv" in options.formats:
                    csv_count += len(serials) * len(options.layouts)
            if not count:
                raise ValueError(tr("error.none"))
            self.example_path.setText(tr("save.example", path=example.relative_to(options.destination)))
            self.example_path.setToolTip(str(example))
            parts = [tr("summary.scans", count=count)]
            if books:
                parts.append(f"{books} Excel")
            if csv_count:
                parts.append(f"{csv_count} CSV")
            if options.index:
                parts.append(tr("summary.index"))
            self.status.setText("   ·   ".join(parts))
            self.review.setEnabled(self.worker is None)
        except ValueError as exc:
            self.status.setText(display(exc))

    def plot_scan(self):
        try:
            if not self.spectrum_id.text().strip().isdecimal():
                raise ValueError(tr("error.previewID"))
            n = int(self.spectrum_id.text())
            if n not in self.preview_run.ids:
                raise ValueError(tr("error.unavailable", number=n))
            spectrum_dialog(self, self.preview_run, n, self.preview_plan)
        except Exception as exc:
            QMessageBox.warning(self, tr("error.preview"), display(exc))

    def audit_saved(self):
        if self.worker or not self.receipts:
            return
        records = self.receipts
        clock = ActiveClock()
        self.start(lambda check, progress: recheck(records, check, progress, clock),
                   lambda result: show_audit(self, result), clock=clock, auditing=True)

    def review_plan(self):
        if self.timer.isActive():
            self.rebuild()
        if not self.review.isEnabled():
            return
        targets = self.targets()
        try:
            settings = self.settings()
        except (OSError, ValueError) as exc:
            report_dialog(self, tr("review.error"), display(exc))
            return
        language = self.language.currentData()

        def confirm(result):
            if language != self.language.currentData():
                # Build the complete review in the newly selected language.
                self.rebuild()
                self.review_plan()
                return
            batch, report = result
            if batch.jobs:
                accepted = report_dialog(self, tr("review.title"), report, True)
            else:
                report_dialog(self, tr("review.title"), report)
                return
            if not accepted:
                return
            clock = ActiveClock()
            self.receipts = ()
            self.reverify.setEnabled(False)
            records = ()

            def export(check, progress):
                nonlocal records
                summary = convert(batch, check, progress, clock)
                records = receipt(batch, settings, check)
                return summary

            def finished(summary):
                self.receipts = records
                self.reverify.setEnabled(bool(records))
                if report_dialog(self, tr("review.done"), summary, reverify=bool(records)):
                    self.audit_saved()

            self.start(export, finished, clock=clock)

        self.start(lambda check, progress: prepare(targets, settings, check, progress),
                   confirm, reviewing=True)

    def start(self, task, callback, clock=None, reviewing=False, auditing=False):
        if self.worker is not None:
            return
        if self.timer.isActive():
            self.rebuild()
        self.reviewing = reviewing
        self.auditing = auditing
        self.monitored = clock is not None
        self.content.setEnabled(False)
        self.review.hide()
        self.cancel.show()
        self.cancel.setEnabled(True)
        self.pause_button.setVisible(self.monitored)
        self.pause_button.setEnabled(True)
        self.discovery_text = None
        self.scroller.setVisible(not self.monitored)
        self.monitor.setVisible(self.monitored)
        if self.monitored:
            self.monitor.begin(clock, auditing=auditing)
        self.worker_status()
        self.completed = callback
        self.outcome = self.failure = None
        self.worker = Worker(task)
        self.worker.message.connect(self.show_progress)
        self.worker.result.connect(self.store_result)
        self.worker.error.connect(self.store_error)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def worker_status(self):
        paused = self.monitored and self.worker is not None and not self.worker.running.is_set()
        self.pause_button.setText(tr("resume" if paused else "pause"))
        if not self.cancel.isEnabled():
            self.status.setText(tr("status.cancel"))
        elif self.monitored:
            status = "status.auditing" if self.auditing else "status.converting"
            self.status.setText(tr("paused" if paused else status))
        else:
            status = "status.review" if self.reviewing else "status.discover"
            self.status.setText(display(self.discovery_text) if self.discovery_text else tr(status))

    def show_progress(self, update):
        if isinstance(update, str):
            self.discovery_text = update
            self.worker_status()
        else:
            self.monitor.receive(update)

    def toggle_pause(self):
        if not self.worker or not self.monitored:
            return
        paused = self.worker.running.is_set()
        if paused:
            self.worker.running.clear()
            self.monitor.pause(True)
        else:
            self.monitor.pause(False)
            self.worker.running.set()
        self.worker_status()

    def store_result(self, result):
        self.outcome = result

    def store_error(self, text):
        self.failure = text

    def finish(self):
        self.worker.deleteLater()
        self.worker = None
        if self.monitored:
            elapsed = self.monitor.end()
            if self.outcome is not None and not self.auditing:
                self.outcome = tr("summary.active", time=elapsed) + "\n" + display(self.outcome)
        self.cancel.hide()
        self.pause_button.hide()
        self.monitor.hide()
        self.scroller.show()
        self.content.setEnabled(True)
        self.review.show()
        # Confirming the review can start the conversion worker immediately.
        # Clear only the finished worker's callbacks before invoking its result.
        completed, outcome, failure = self.completed, self.outcome, self.failure
        self.outcome = self.completed = self.failure = None
        if failure:
            if self.reviewing and getattr(failure, "key", "") == "job.conflict":
                self.resolve_conflict(failure)
            elif self.reviewing:
                report_dialog(self, tr("review.error"), display(failure))
            else:
                QMessageBox.warning(self, APP_NAME, display(failure))
        elif outcome is not None and self.auditing and not self.cancel.isEnabled():
            outcome.details.close()
        elif outcome is not None and (self.monitored or self.cancel.isEnabled()):
            completed(outcome)
        if self.worker is None:
            self.rebuild()

    def interrupt(self):
        if self.worker:
            self.worker.requestInterruption()
            self.worker.running.set()
            self.pause_button.setEnabled(False)
            self.cancel.setEnabled(False)
            self.worker_status()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            self.interrupt()
        else:
            event.accept()
