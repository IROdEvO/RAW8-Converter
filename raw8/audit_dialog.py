"""View a saved-data audit and optionally save its complete CSV report."""

from pathlib import Path

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QLabel,
                               QMessageBox, QPlainTextEdit, QVBoxLayout)

from .localization import tr


def show_audit(parent, result):
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("audit.button"))
    dialog.resize(840, 480)
    layout = QVBoxLayout(dialog)
    title = result.status
    if result.unavailable and result.errors:
        title += "  ·  FAIL"
    layout.addWidget(QLabel(title, objectName="heading"))
    summary = QLabel(tr("audit.count", raw=result.raw, books=result.books, csvs=result.csvs,
                        reports=result.reports, values=result.values,
                        errors=result.errors, unavailable=result.unavailable))
    summary.setWordWrap(True)
    layout.addWidget(summary)
    body = QPlainTextEdit()
    body.setReadOnly(True)
    lines = [tr("audit.description")]
    for status, path, sheet, cell, expected, found in result.preview:
        lines.extend(["", f"{status}   {path}", tr("audit.detail", sheet=sheet, cell=cell,
                                                  expected=expected, found=found)])
    if result.errors + result.unavailable > len(result.preview):
        lines.append(tr("audit.more"))
    body.setPlainText("\n".join(lines))
    layout.addWidget(body)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText(tr("close"))
    buttons.rejected.connect(dialog.reject)
    save = buttons.addButton(tr("audit.export"), QDialogButtonBox.ActionRole)
    layout.addWidget(buttons)

    def export():
        name, _ = QFileDialog.getSaveFileName(dialog, tr("audit.export"), "RAW8-verification.csv",
                                              "CSV (*.csv)", options=QFileDialog.DontConfirmOverwrite)
        if not name:
            return
        try:
            path = Path(name)
            result.export(path if path.suffix else path.with_suffix(".csv"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(dialog, tr("audit.export"), tr("audit.saveError", error=str(exc)))

    save.clicked.connect(export)
    try:
        dialog.exec()
    finally:
        result.details.close()
        dialog.deleteLater()
