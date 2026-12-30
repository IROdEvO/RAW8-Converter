"""Select a single input root or several folders in the same directory."""

import os
from pathlib import Path

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QStyle, QVBoxLayout,
)

from .localization import display, tr
from .reader import directory, redirected


class FolderPicker(QDialog):
    def __init__(self, parent, previous):
        super().__init__(parent)
        self.setWindowTitle(tr("folder.title"))
        self.resize(740, 520)
        self.chosen = ()
        self.current = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("folder.title"), objectName="heading"))
        hint = QLabel(tr("folder.hint"), objectName="hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        navigation = QHBoxLayout()
        self.up = QPushButton(tr("folder.up"))
        self.up.clicked.connect(self.go_up)
        navigation.addWidget(self.up)
        self.location = QLineEdit()
        self.location.setAccessibleName(tr("folder.path"))
        self.location.setPlaceholderText(tr("folder.paste"))
        self.location.returnPressed.connect(self.go_to_path)
        self.location.textEdited.connect(self.update_count)
        navigation.addWidget(self.location, 1)
        jump = QPushButton(tr("folder.go"))
        jump.setToolTip(tr("folder.jump"))
        jump.clicked.connect(self.jump)
        navigation.addWidget(jump)
        layout.addLayout(navigation)

        self.folders = QListWidget()
        self.folders.setAccessibleName(tr("folder.list"))
        self.folders.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.folders.setUniformItemSizes(True)
        self.folders.setAlternatingRowColors(True)
        self.folders.itemDoubleClicked.connect(self.open_child)
        self.folders.itemSelectionChanged.connect(self.update_count)
        layout.addWidget(self.folders, 1)
        self.count = QLabel(objectName="accent")
        self.count.setWordWrap(True)
        layout.addWidget(self.count)
        actions = QHBoxLayout()
        cancel = QPushButton(tr("cancel"))
        cancel.clicked.connect(self.reject)
        self.use_current = QPushButton(tr("folder.current"))
        self.use_current.setToolTip(tr("folder.include"))
        self.use_current.clicked.connect(self.choose_current)
        self.select = QPushButton(tr("folder.single"), objectName="primary")
        self.select.clicked.connect(self.choose_selected)
        for btn in (self.up, jump, cancel, self.use_current, self.select):
            btn.setAutoDefault(False)
        actions.addWidget(cancel)
        actions.addStretch()
        actions.addWidget(self.use_current)
        actions.addWidget(self.select)
        layout.addLayout(actions)
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self.focus_path)
        QShortcut(QKeySequence("Alt+Up"), self).activated.connect(self.go_up)
        start = previous[0].parent if previous else Path.home()
        if not self.navigate(start, previous):
            self.navigate(Path.cwd())

    def focus_path(self):
        self.location.setFocus()
        self.location.selectAll()

    def go_up(self):
        if self.current:
            self.navigate(self.current.parent)

    def go_to_path(self):
        value = self.location.text().strip().strip('"')
        if value:
            try:
                path = Path(value).expanduser()
            except RuntimeError as exc:
                QMessageBox.warning(self, tr("folder.error"), display(exc))
                return
            if not path.is_absolute() and self.current:
                path = self.current / path
            self.navigate(Path(os.path.abspath(path)))

    def jump(self):
        location = QFileDialog.getExistingDirectory(self, tr("folder.navigate"),
                                                    str(self.current or ""))
        if location:
            self.navigate(Path(location))

    def open_child(self, item):
        self.navigate(self.current / item.text())

    def navigate(self, path, previous=()):
        try:
            folder = directory(path)
            names = []
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False) and not redirected(
                                entry.stat(follow_symlinks=False)):
                            names.append(entry.name)
                    except OSError:
                        continue
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("folder.error"), display(exc))
            self.location.setText(str(self.current or ""))
            self.update_count()
            return False
        self.current = folder
        self.location.setText(str(folder))
        self.up.setEnabled(folder != folder.parent)
        selected = set(previous)
        icon = self.style().standardIcon(QStyle.SP_DirIcon)
        self.folders.blockSignals(True)
        self.folders.clear()
        for name in sorted(names, key=str.casefold):
            item = QListWidgetItem(icon, name, self.folders)
            if folder / name in selected:
                item.setSelected(True)
        self.folders.blockSignals(False)
        self.update_count()
        self.folders.setFocus()
        if self.folders.selectedItems():
            self.folders.scrollToItem(self.folders.selectedItems()[0])
        return True

    def update_count(self):
        count = len(self.folders.selectedItems())
        pending = self.current is None or self.location.text() != str(self.current)
        self.select.setEnabled(bool(count) and not pending)
        self.use_current.setEnabled(not pending)
        self.select.setText(tr("folder.select", count=count) if count != 1 else tr("folder.single"))
        if pending:
            self.count.setText(tr("folder.enter"))
        elif count:
            self.count.setText(tr("folder.count", count=count))
        else:
            self.count.setText(tr("folder.all"))

    def choose_current(self):
        if self.current:
            self.chosen = (self.current,)
            self.accept()

    def choose_selected(self):
        self.chosen = tuple(self.current / item.text() for item in self.folders.selectedItems())
        if self.chosen:
            self.accept()
