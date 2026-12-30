"""Optional Qt smoke tests. No visible window, persisted user settings or exports."""

import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from raw8.localization import set_language, tr
from raw8.reader import Acquisition


@unittest.skipUnless(find_spec("PySide6"), "Requires the desktop dependencies")
class InterfaceLanguageTests(unittest.TestCase):
    def test_batch_cuts_follow_calibration_across_previews_and_rescan(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox
        from raw8.interface import Window

        self.app = QApplication.instance() or QApplication(["RAW8", "-platform", "offscreen"])
        self.addCleanup(set_language, "en")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            prefs = QSettings(str(root / "test.ini"), QSettings.IniFormat)
            with patch("raw8.interface.QSettings", return_value=prefs):
                window = Window()

            def acquisition(name, middle=2.5, single=False):
                grids = {"A": (1., 2., 3.)}
                if not single:
                    grids["B"] = (2., middle, 4.)
                files = {s: {1: root / name / f"{s}_1.Raw8"} for s in grids}
                return Acquisition(root / name, files, grids, (1,), frozenset())

            def deliver_index(task, callback):
                callback(([acquisition("first"), acquisition("second"),
                           acquisition("different", 2.75), acquisition("single", single=True)], []))

            def spin():
                return window.cuts.itemAt(1).widget().findChild(QDoubleSpinBox)

            def selector():
                return window.cuts.itemAt(0).widget().findChild(QComboBox)

            try:
                with patch.object(window, "start", side_effect=deliver_index):
                    window.index((root,))
                    self.assertEqual(window.detector_gaps, {root / "single": ("B",)})
                    self.assertIn(tr("table.detectors"), window.describe_folder(root / "single")[-1])
                    window.search.setText("single")
                    window.rebuild()
                    self.assertEqual(window.model.keys, [root / "single"])
                    self.assertEqual(len(window.targets()), 4)
                    window.mark("remove")
                    self.assertEqual({r.folder for r in window.targets()},
                                     {root / "first", root / "second", root / "different"})
                    window.search.clear()
                    window.rebuild()
                    self.assertFalse(window.detector_gaps)
                    window.arrange.setCurrentIndex(1)
                    window.method.setCurrentIndex(window.method.findData("manual"))
                    spin().setValue(2.25)
                    window.example.setCurrentIndex(1)
                    self.assertEqual(list(window.manual.values()), [2.25])
                    selector().setCurrentIndex(selector().findData("next"))
                    window.refresh()
                    self.assertNotIn(root / "single", window.checked)
                    self.assertEqual(list(window.manual.values()), ["next"])
                    window.example.setCurrentIndex(2)
                    # Only an internal pixel changed. The overlap endpoints are identical.
                    self.assertEqual(list(window.manual.values()), [2.5])
                    self.assertIn(tr("cut.differentGrid"), window.notes.text())
                    spin().setValue(2.75)
                    window.example.setCurrentIndex(0)
                    self.assertEqual(list(window.manual.values()), ["next"])
                    selector().setCurrentIndex(selector().findData("custom"))
                    self.assertEqual(list(window.manual.values()), [2.25])
                    window.reset_cuts()
                    window.example.setCurrentIndex(1)
                    self.assertEqual(list(window.manual.values()), [2.5])
                    window.example.setCurrentIndex(2)
                    self.assertEqual(list(window.manual.values()), [2.75])
            finally:
                window.close()
                self.app.processEvents()

    def test_switch_preserves_selection_and_manual_settings(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QDoubleSpinBox
        from raw8.interface import Window
        from raw8.ui_text import update_qt_language

        self.app = QApplication.instance() or QApplication(["RAW8", "-platform", "offscreen"])
        self.addCleanup(set_language, "en")
        self.addCleanup(update_qt_language, "en")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            preferences = QSettings(str(folder / "test.ini"), QSettings.IniFormat)
            with patch("raw8.interface.QSettings", return_value=preferences):
                window = Window()
                self.assertEqual(window.language.currentData(), "en")
                grids = {"A": (1., 2., 3.), "B": (2., 2.5, 4.)}
                files = {s: {n: folder / f"{s}_{n}.Raw8" for n in (2, 10)} for s in grids}
                run = Acquisition(folder, files, grids, (2, 10), frozenset())
                window.root = folder
                window.input_folders = (folder,)
                window.runs = [run]
                window.search.setText(folder.name)
                window.rebuild()
                self.assertEqual(window.model.keys, [folder])
                window.mark("add")
                self.assertEqual(window.targets(), [run])
                window.arrange.setCurrentIndex(1)
                window.method.setCurrentIndex(window.method.findData("manual"))
                window.cuts.itemAt(1).widget().findChild(QDoubleSpinBox).setValue(2.25)
                before_preview = window.settings()
                window.spectrum_id.setText("10")
                self.assertEqual(window.settings(), before_preview)
                window.csv.setChecked(True)
                window.analysis.setChecked(True)
                window.destination = folder / "results"
                self.assertEqual(window.naming.currentData(), "standard")
                window.naming.setCurrentIndex(window.naming.findData("filename"))
                self.assertIn(f"{folder.name}_merged_Manual", window.example_path.text())
                window.naming.setCurrentIndex(window.naming.findData("folder"))
                self.assertIn("Manual_", window.example_path.text())
                original = window.settings()
                self.assertEqual(list(original.manual.values()), [2.25])
                for code in ("zh_CN", "en", "zh_CN"):
                    window.language.setCurrentIndex(window.language.findData(code))
                    self.assertEqual(window.language.currentData(), code)
                    self.assertEqual(preferences.value("language"), code)
                    self.assertEqual(window.search.placeholderText(), tr("input.filter"))
                    self.assertEqual(window.method.currentText(), tr("method.manual"))
                    self.assertEqual(window.review.text(), tr("review.button"))
                    self.assertEqual(window.naming.currentText(), tr("save.naming.folder"))
                    self.assertEqual(window.naming_help.text(), tr("save.namingHelp.folder"))
                    self.assertEqual(window.settings(), original)
                    self.assertEqual(window.checked, {folder})
                    self.assertEqual(window.spectrum_id.text(), "10")
                    self.assertEqual(window.search.text(), folder.name)
                reopened = Window()
                self.assertEqual(reopened.language.currentData(), "zh_CN")
                self.assertEqual(reopened.review.text(), "检查导出设置  →")
                reopened.close()
                window.close()
                self.app.processEvents()
