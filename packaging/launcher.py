"""Frozen entry point. The package test only runs built-in synthetic fixtures."""
import json
import sys
import traceback
from pathlib import Path

import main


def check_package():
    import tempfile
    import time
    from unittest.mock import patch

    import make_demo_data
    from PySide6.QtCore import QSettings, QTimer, qVersion
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox
    from raw8 import __version__
    from raw8.interface import Window

    def require(condition, label):
        if not condition:
            raise RuntimeError(label)

    def wait():
        deadline = time.monotonic() + 120
        while window.worker and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        require(not window.worker, "Worker timeout")

    def close_plot():
        dialog = app.activeModalWidget()
        if dialog:
            if not isinstance(dialog, QMessageBox) and not dialog.grab().isNull():
                seen.append(dialog.windowTitle())
            dialog.reject()

    def audit(parent, result):
        results.append([result.status, result.raw, result.books, result.csvs,
                        result.values, result.errors, result.unavailable])
        result.details.close()

    def exercise():
        try:
            require(qVersion() == "6.10.1", qVersion())
            require(app.styleSheet() and app.applicationVersion() == __version__, "Style/version")
            for path in Path(main.__file__).parent.joinpath("raw8/assets").glob("*.svg"):
                require(not QIcon("raw8assets:" + path.name).pixmap(32, 32).isNull(), path.name)
            require(not app.windowIcon().pixmap(32, 32).isNull(), "App icon")
            window.language.setCurrentIndex(window.language.findData("zh_CN"))
            require(window.reverify.text() == "重新核验已保存的数据" and app._raw8_translator,
                    "Chinese resources")
            window.language.setCurrentIndex(window.language.findData("en"))
            require(window.reverify.text() == "Re-verify saved data", "English translation")
            window.show_about()
            require(any(__version__ in x.text() for x in window.about_dialog.findChildren(QLabel)), "About")
            window.about_dialog.close()
            window.index((base / "demo_data",))
            wait()
            require(len(window.runs) == 3, "Acquisition discovery")
            window.destination = base / "Export results 导出"
            window.destination.mkdir()
            window.arrange.setCurrentIndex(1)
            window.csv.setChecked(True)
            window.analysis.setChecked(True)
            window.update_state()
            window.spectrum_id.setText("1")
            QTimer.singleShot(300, close_plot)
            window.plot_scan()
            require(seen and not warnings, "Spectrum preview")
            window.review.click()
            wait()
            require(window.reverify.isEnabled(), "Conversion failed")
            window.reverify.click()
            wait()
            require(results == [["PASS", 240, 6, 6, 469504, 0, 0]] and not warnings,
                    f"Unexpected result {results} {warnings}")
            require(window.monitor.auditing and window.monitor.overall.value() == 1000, "Progress")
            app.exit(0)
        except BaseException:
            failures.append(traceback.format_exc())
            app.exit(1)

    def create():
        nonlocal app, window
        app = QApplication.instance()
        window = Window()
        QTimer.singleShot(0, exercise)
        return window

    app = window = None
    results, failures, seen = [], [], []
    with tempfile.TemporaryDirectory(prefix="RAW8 test 数据 ") as tmp:
        base = Path(tmp)
        with patch.object(make_demo_data, "__file__", str(base / "demo.py")):
            make_demo_data.main()
        prefs = QSettings(str(base / "settings.ini"), QSettings.IniFormat)
        with patch.object(main, "Window", create), \
             patch("raw8.interface.QSettings", return_value=prefs), \
             patch("raw8.interface.report_dialog", side_effect=lambda *a, **kw: len(a) == 4 and a[3]), \
             patch("raw8.interface.show_audit", side_effect=audit), \
             patch.object(QMessageBox, "warning") as warning:
            warnings = warning.call_args_list
            try:
                main.main()
            except SystemExit as exc:
                require(exc.code == 0 and results, str(failures))
    return {"version": __version__, "qt": qVersion(), "verification": results[0]}


if __name__ == "__main__":
    if sys.argv[1:] == ["--raw8-package-test"]:
        with Path("raw8-package-test.json").open("x", encoding="utf-8") as f:
            try:
                json.dump(check_package(), f)
            except BaseException:
                json.dump({"failure": traceback.format_exc()}, f)
                sys.exit(1)
    else:
        main.main()
