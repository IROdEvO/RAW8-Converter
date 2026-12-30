"""Only synthetic RAW8 files in private temporary folders, faults on copies."""

import csv
import os
import shutil
import tempfile
import time
import unittest
from importlib.util import find_spec
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from make_demo_data import fixture
from raw8.audit_progress import AuditProgress, INITIAL, saved_bytes
from raw8.jobs import Settings, Cancelled, convert, prepare
from raw8.merger import Join
from raw8.progress import ActiveClock
from raw8.reader import discover, source_stamp
from raw8.recheck import receipt, recheck


def ignore(*args):
    pass


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "实验"
        self.folder.mkdir()
        for n in (2, 10):
            fixture(self.folder / f"A_{n}.Raw8", "A", [400, 401.125, 402],
                    [n, -n / 8, 65535])
            fixture(self.folder / f"B_{n}.Raw8", "B", [401, 402, 403], [1, n * 3, -0.0])
        self.sources = {p: p.read_bytes() for p in self.folder.iterdir()}

    def convert(self, method="separate", layouts=("avasoft",), exclude=False,
                formats=("xlsx",), index=False):
        runs, warnings = discover(self.folder)
        self.assertFalse(warnings)
        dest = self.root / method
        dest.mkdir()
        opts = Settings(dest, formats, method, layouts=layouts, exclude=exclude, index=index,
                        manual={Join("A", "B", 401., 402.): 401.125}, manual_grids=runs[0].grids)
        batch, _ = prepare(runs, opts)
        self.assertFalse(receipt(batch, opts))
        summary = convert(batch, ignore, ignore)
        self.assertTrue(batch.succeeded, summary)
        return receipt(batch, opts)

    def audit(self, records, **kwargs):
        result = recheck(records, **kwargs)
        self.addCleanup(result.details.close)
        return result

    def test_fresh_all_layouts_and_merges(self):
        for method in ("separate", "next", "previous", "auto", "keep", "manual"):
            with self.subTest(method=method):
                records = self.convert(method, ("avasoft", "analysis"), formats=("xlsx", "csv"), index=True)
                events = []
                with patch("raw8.reader.read_raw8", side_effect=AssertionError), \
                        patch("raw8.merger.plan_pixels", side_effect=AssertionError), \
                        patch("raw8.verification._expected_table", side_effect=AssertionError):
                    r = self.audit(records, progress=events.append)
                self.assertEqual(r.status, "PASS", r.preview)
                self.assertEqual((r.raw, r.books), (4, 2))
                self.assertEqual((r.csvs, r.reports), (4 if method == "separate" else 2, 1))
                self.assertGreater(r.values, 20)
                self.assertEqual(events[-1].overall, 1)
                self.assertEqual(events[-1].seconds_left, 0)
                self.assertEqual(events[-1].counts.values["current"], r.books + r.csvs)
                self.assertEqual(events[-1].counts.values["values"], r.values)
                self.assertEqual(events[-1].operation.key, "audit.final")
                self.assertTrue(all(a.overall <= b.overall for a, b in zip(events, events[1:])))
        self.assertEqual(self.sources, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_audit_eta_by_stage_and_pause(self):
        spec, = self.convert("next", formats=("xlsx", "csv"))
        result = self.audit((spec,))
        events = []
        now = 0
        clock = ActiveClock(lambda: now)
        meter = AuditProgress((spec, spec), result, events.append, clock)
        meter.begin(1, spec)
        now += 4
        meter.update(0.5)
        self.assertEqual(events[-1].files_left, 6)
        self.assertEqual(events[-1].read_seconds_left, 12)
        self.assertGreater(events[-1].seconds_left, 12)
        clock.pause(True)
        now += 90
        clock.pause(False)
        now += 4
        meter.finish()
        book, = spec.books
        data, = spec.csvs
        meter.start("xlsx", saved_bytes(spec.books[book][1]), book.name)
        now += 10
        meter.finish()
        meter.start("csv", saved_bytes(spec.csvs[data][1]), data.name)
        now += 1
        meter.update(0.5)
        # 1 second of CSV left here. The next folder needs 8 + 10 + 2 seconds.
        final = 2 * (1 + len(spec.sources) + 2) * INITIAL["final"]
        self.assertAlmostEqual(events[-1].seconds_left, 21 + final)
        now += 1
        meter.finish()
        self.assertEqual(events[-1].folder, 1)
        meter.begin(2, spec)
        self.assertEqual(events[-1].folder, 0)
        self.assertAlmostEqual(events[-1].seconds_left, 20 + final)

    def test_incomplete(self):
        fixture(self.folder / "A_3.Raw8", "A", [400, 401.125, 402], [0, 1, 2])
        for method in ("separate", "next"):
            r = self.audit(self.convert(method, ("avasoft", "analysis"), True, ("csv", "xlsx")))
            self.assertEqual(r.status, "PASS", r.preview)
            self.assertEqual(r.raw, 5)

    def test_csv_only_and_faults_on_copies(self):
        spec, = self.convert(layouts=("avasoft", "analysis"), formats=("csv",))
        r = self.audit((spec,))
        self.assertEqual((r.status, r.raw, r.books, r.csvs), ("PASS", 4, 0, 4), r.preview)
        r.export(spec.output_folder / "my audit.csv")
        self.assertEqual(self.audit((spec,)).status, "PASS")
        for fault, row, col, value in (
            ("intensity", 8, 2, "0.25"), ("wavelength", 8, 1, "401,125"),
            ("metadata", 3, 2, "1.6"), ("blank", 2, 2, "0"), ("nan", 9, 2, "NaN"),
            ("header", 1, 2, "Scan_0099"), ("zero", 4, 2, "0.0"), ("removed", 2, 0, None),
            ("swapped", 0, 0, None), ("extra", 0, 0, None), ("truncated", 0, 0, None),
            ("extra_row", 0, 0, None), ("detector", 0, 0, None),
        ):
            with self.subTest(fault=fault):
                serial = "B" if fault == "zero" else "A"
                layout = "analysis" if fault in ("header", "zero", "removed", "swapped") else "avasoft"
                original = next(p for p, (l, _, s) in spec.csvs.items() if (l, s) == (layout, serial))
                with original.open(encoding="utf-8", newline="") as src:
                    rows = list(csv.reader(src))
                if fault == "removed":
                    del rows[row-1]
                elif fault == "swapped":
                    for fields in rows:
                        fields[1], fields[2] = fields[2], fields[1]
                elif fault == "extra":
                    rows[1].append("")
                elif fault == "truncated":
                    rows[1].pop()
                elif fault == "extra_row":
                    rows.append([])
                elif fault == "detector":
                    serial = "B"
                else:
                    rows[row-1][col-1] = value
                path = self.root / f"{fault}.csv"
                with path.open("w", encoding="utf-8", newline="") as dst:
                    csv.writer(dst).writerows(rows)
                outputs = spec.csvs.copy()
                del outputs[original]
                outputs[path] = (layout, source_stamp(path), serial)
                r = self.audit((replace(spec, csvs=outputs),))
                self.assertEqual(r.status, "FAIL", r.preview)
                self.assertTrue(any(issue[1] == str(path) for issue in r.preview))
                if fault == "intensity":
                    self.assertEqual(r.preview[0][2:], ("A_01", "B8", "-0.25", "0.25"))
        self.assertEqual(self.sources, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_multiple_acquisitions_and_complete_coverage(self):
        second = self.root / "session2"
        shutil.copytree(self.folder, second)
        runs, warnings = discover(self.root)
        self.assertFalse(warnings)
        dest = self.root / "outputs"
        dest.mkdir()
        opts = Settings(dest, ("csv", "xlsx"), layouts=("avasoft", "analysis"),
                        index=True, source_root=self.root, keep_folder=True, naming="folder")
        batch, _ = prepare(runs, opts)
        convert(batch, ignore, ignore)
        records = receipt(batch, opts)
        self.assertEqual(len(records), 2)
        r = self.audit(records)
        self.assertEqual((r.status, r.raw, r.books, r.csvs, r.reports), ("PASS", 8, 4, 8, 1), r.preview)
        first, last = records
        csvs = last.csvs.copy()
        path, _ = csvs.popitem()
        self.assertEqual(self.audit((first, replace(last, csvs=csvs))).status, "FAIL")
        path.unlink()
        r = self.audit(records)
        self.assertEqual((r.status, r.books, r.csvs), ("Could not verify", 4, 7))

    def test_mixed_batch_csv_availability(self):
        spec, = self.convert("next", ("avasoft", "analysis"), formats=("xlsx", "csv"), index=True)
        original = next(p for p, (layout, _, _) in spec.csvs.items() if layout == "analysis")
        with original.open("rb") as held:
            if os.name != "nt":
                import fcntl
                fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.audit((spec,)).status, "Could not verify")
        duplicate = spec.output_folder / "duplicate.csv"
        shutil.copyfile(original, duplicate)
        self.assertEqual(self.audit((spec,)).status, "FAIL")
        duplicate.unlink()
        path = self.root / "damaged.csv"
        path.write_bytes(original.read_bytes().replace(b"Scan_0002", b"Scan_9999"))
        outputs = spec.csvs.copy()
        layout, stamp, serial = outputs.pop(original)
        outputs[path] = layout, source_stamp(path), serial
        r = self.audit((replace(spec, csvs=outputs),))
        self.assertEqual((r.status, r.books, r.csvs, r.errors), ("FAIL", 2, 2, 1), r.preview)
        outputs[path] = layout, stamp, serial
        r = self.audit((replace(spec, csvs=outputs),))
        self.assertEqual(r.status, "Could not verify")
        self.assertEqual(r.errors, 1)
        path.unlink()
        self.assertEqual(self.audit((replace(spec, csvs=outputs),)).status, "Could not verify")
        path.write_bytes(b"\xff")
        outputs[path] = layout, source_stamp(path), serial
        self.assertEqual(self.audit((replace(spec, csvs=outputs),)).status, "Could not verify")
        log, baseline, digest = spec.index
        self.assertEqual(self.audit((replace(spec, index=(log, baseline, b"bad")),)).status,
                         "Could not verify")

    def test_deliberate_faults_on_copies(self):
        spec, = self.convert()
        original, = spec.books
        snapshot = original.read_bytes()
        for fault in ("value", "row", "columns", "sheet", "metadata", "extra", "decimal", "blank", "nan"):
            with self.subTest(fault=fault):
                path = self.root / (fault + ".xlsx")
                shutil.copyfile(original, path)
                with ZipFile(path) as z:
                    parts = {name: z.read(name) for name in z.namelist()}
                sheet = "xl/worksheets/sheet1.xml"
                xml = parts[sheet]
                if fault == "row":
                    start = xml.index(b'<row r="8">')
                    xml = xml[:start] + xml[xml.index(b"</row>", start) + 6:]
                elif fault == "sheet":
                    del parts["xl/worksheets/sheet2.xml"]
                elif fault == "columns":
                    from xml.etree import ElementTree as ET
                    root = ET.fromstring(xml)
                    for row in root.findall(".//{*}row"):
                        if len(row) == 3:
                            left, right = row[1], row[2]
                            left[:], right[:] = list(right), list(left)
                    xml = ET.tostring(root)
                else:
                    old, new = {
                        "value": (b"<v>-0.25</v>", b"<v>0.25</v>"),
                        "metadata": (b"<v>1.5</v>", b"<v>1.6</v>"),
                        "extra": (b"</sheetData>", b'<row r="10"/></sheetData>'),
                        "decimal": (b"401.125", b"401,125"),
                        "blank": (b'<row r="2">', b'<row r="2"><c r="B2"><v>0</v></c>'),
                        "nan": (b"<v>65535</v>", b"<v>NaN</v>"),
                    }[fault]
                    self.assertIn(old, xml)
                    xml = xml.replace(old, new, 1)
                parts[sheet] = xml
                with ZipFile(path, "w") as z:
                    for key, content in parts.items():
                        z.writestr(key, content)
                # Pin the copy itself to test comparison, independently of change detection.
                copy = replace(spec, books={path: ("avasoft", source_stamp(path))})
                r = self.audit((copy,))
                self.assertEqual(r.status, "FAIL", r.preview)
                self.assertTrue(r.errors)
                self.assertEqual(r.preview[0][1], str(path))
                if fault == "value":
                    self.assertEqual(r.preview[0][2:5], ("A_01", "B8", "-0.25"))
                    report = self.root / "audit.csv"
                    r.export(report)
                    with report.open(encoding="utf-8-sig", newline="") as stream:
                        self.assertEqual(list(csv.reader(stream))[3][3], "B8")
                    with self.assertRaises(FileExistsError):
                        r.export(report)
        self.assertEqual(original.read_bytes(), snapshot)
        self.assertEqual(self.sources, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_unavailable_and_extra_files(self):
        spec, = self.convert()
        book, = spec.books
        raw = next(iter(spec.sources))
        for path in (raw, book):
            other = self.root / path.name
            absent = replace(spec, sources={other: source_stamp(raw)}) if path == raw else \
                replace(spec, books={other: spec.books[book]})
            self.assertEqual(self.audit((absent,)).status, "Could not verify")
        changed = replace(spec, books={book: ("avasoft", ())})
        self.assertEqual(self.audit((changed,)).status, "Could not verify")
        lock = book.with_name("~$" + book.name)
        lock.touch()
        self.assertEqual(self.audit((spec,)).status, "Could not verify")
        lock.unlink()
        with book.open("rb") as held:
            if os.name != "nt":
                import fcntl
                fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.audit((spec,)).status, "Could not verify")
        shutil.copyfile(raw, self.folder / "A_999.Raw8")
        self.assertEqual(self.audit((spec,)).status, "FAIL")

    def test_cancel(self):
        records = self.convert()
        with self.assertRaises(Cancelled):
            recheck(records, lambda: (_ for _ in ()).throw(Cancelled()))

    def test_more_than_500_columns_and_extra_book(self):
        for n in range(11, 520):
            fixture(self.folder / f"A_{n}.Raw8", "A", [400, 401.125, 402],
                    [n, n / 7, 65535])
        spec, = self.convert(layouts=("analysis",))
        r = self.audit((spec,))
        self.assertEqual(r.status, "PASS", r.preview)
        self.assertEqual(r.raw, 513)
        self.assertEqual(r.values, 4 * (512 + 3))
        shutil.copyfile(next(iter(spec.books)), spec.output_folder / "duplicate.xlsx")
        self.assertEqual(self.audit((spec,)).status, "FAIL")

    def test_change_on_disk_and_during_audit(self):
        spec, = self.convert()
        book, = spec.books
        copy = self.root / "copy.xlsx"
        shutil.copyfile(book, copy)
        changed = replace(spec, books={copy: ("avasoft", source_stamp(copy))})
        stamp = copy.stat()
        os.utime(copy, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 5000000000))
        self.assertEqual(self.audit((changed,)).status, "Could not verify")
        changed = replace(spec, books={copy: ("avasoft", source_stamp(copy))})
        copy.write_bytes(b"unreadable")
        self.assertEqual(self.audit((changed,)).status, "Could not verify")
        missing = replace(spec, books={self.root / "absent.xlsx": ("avasoft", None)})
        self.assertEqual(self.audit((missing,)).status, "Could not verify")
        raw = next(iter(spec.sources))
        alt = self.root / raw.name
        shutil.copyfile(raw, alt)
        moved = replace(spec, sources={alt: source_stamp(alt)})
        alt.write_bytes(b"changed")
        self.assertEqual(self.audit((moved,)).status, "Could not verify")

    @unittest.skipUnless(find_spec("PySide6"), "Requires Qt")
    def test_button_and_report_offscreen(self):
        from PySide6.QtCore import QSettings, QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton
        from raw8.audit_dialog import show_audit
        from raw8.interface import Window
        from raw8.localization import tr
        from raw8.widgets import report_dialog

        app = QApplication.instance() or QApplication(["RAW8", "-platform", "offscreen"])
        self.addCleanup(app.setStyleSheet, app.styleSheet())
        app.setStyleSheet(Path(__file__).resolve().parents[1].joinpath("raw8/style.qss").read_text(encoding="utf-8"))
        prefs = QSettings(str(self.root / "ui.ini"), QSettings.IniFormat)
        with patch("raw8.interface.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(window.close)

        def wait():
            end = time.monotonic() + 12
            while window.worker and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.005)
            self.assertIsNone(window.worker)

        report = self.root / "receipt.csv"
        summaries = []

        def yellow(button):
            image = button.grab().toImage()
            return image.pixelColor(6, image.height() // 2).name() in ("#ffda44", "#ffe574")

        def choose_summary_action():
            dialog = app.activeModalWidget()
            audit = dialog.findChild(QPushButton, "reverify")
            close = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Close)
            if not audit:
                dialog.reject()
                return
            summaries.append((audit.text(), yellow(audit), audit.x() < close.mapTo(dialog, close.rect().center()).x()))
            (audit if len(summaries) == 1 else close).click()

        def review_or_summary(parent, title, text, confirm=False, **options):
            if confirm:
                return True
            QTimer.singleShot(0, choose_summary_action)
            return report_dialog(parent, title, text, **options)

        def save_report():
            dialog = app.activeModalWidget()
            try:
                for b in dialog.findChildren(QPushButton):
                    if b.text() == tr("audit.export"):
                        b.click()
            finally:
                dialog.reject()

        def display_result(parent, result):
            QTimer.singleShot(0, save_report)
            show_audit(parent, result)

        with patch("raw8.interface.report_dialog", side_effect=review_or_summary), \
                patch("raw8.interface.show_audit", side_effect=display_result), \
                patch("raw8.audit_dialog.QFileDialog.getSaveFileName",
                      side_effect=[(str(report), ""), (str(self.root / "csv-audit.csv"), "")]), \
                patch("raw8.interface.QMessageBox.warning") as warning:
            self.assertFalse(window.reverify.isEnabled())
            self.assertFalse(yellow(window.reverify))
            window.index((self.folder,))
            wait()
            window.review.click()
            wait()
            self.assertEqual(summaries, [(tr("audit.button"), True, True)])
            self.assertTrue(window.monitor.auditing)
            self.assertEqual(window.monitor.overall.value(), 1000)
            self.assertIn(".xlsx", window.monitor.log.toPlainText())
            self.assertTrue(window.reverify.isEnabled())
            self.assertTrue(yellow(window.reverify))
            warning.assert_not_called()
            self.assertIn("PASS,4,1,", report.read_text(encoding="utf-8-sig"))
            window.csv.setChecked(True)
            window.excel.setChecked(False)
            window.destination = self.root
            window.update_state()
            window.review.click()
            wait()
            self.assertEqual(len(summaries), 2)
            self.assertFalse((self.root / "csv-audit.csv").exists())
            self.assertTrue(window.reverify.isEnabled())
            window.reverify.click()
            self.assertFalse(window.monitor.isHidden())
            self.assertTrue(window.scroller.isHidden())
            self.assertEqual(window.status.text(), tr("status.auditing"))
            self.assertFalse(window.pause_button.isHidden())
            window.pause_button.click()
            self.assertEqual(window.monitor.values[1].text(), tr("paused"))
            window.pause_button.click()
            self.assertIsNone(window.monitor.clock.paused_at)
            wait()
            self.assertTrue(window.monitor.isHidden())
            self.assertFalse(window.scroller.isHidden())
            self.assertIn(".csv", window.monitor.log.toPlainText())
            self.assertEqual(window.monitor.current.value(), 1000)
            self.assertFalse(window.monitor.timer.isActive())
            warning.assert_not_called()
            self.assertIn("PASS,4,0,2,", (self.root / "csv-audit.csv").read_text(encoding="utf-8-sig"))
            with patch("raw8.interface.show_audit") as cancelled_result:
                window.reverify.click()
                window.pause_button.click()
                window.cancel.click()
                wait()
                cancelled_result.assert_not_called()
                self.assertTrue(window.reverify.isEnabled())
                self.assertTrue(window.monitor.isHidden())
