"""Synthetic verification faults. No instrument files or UI needed."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from make_demo_data import fixture
from raw8 import writers
from raw8.jobs import Cancelled, OutputConflict, Settings, convert, prepare
from raw8.reader import discover, read_raw8


def ignore(*args):
    pass


class VerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "log"
        self.dest = self.root / "exports"
        self.run.mkdir()
        self.dest.mkdir()
        for n in (1, 7):
            fixture(self.run / f"A_{n}.Raw8", "A", [400, 401, 402], [10, 20, 30])
            fixture(self.run / f"B_{n}.Raw8", "B", [402, 403, 404], [40, -50, 60.25])
        self.runs, _ = discover(self.run)
        self.settings = Settings(self.dest, ("xlsx", "csv"), method="next",
                                 layouts=("avasoft", "analysis"))

    def batch(self):
        return prepare(self.runs, self.settings)[0]

    def test_pixel_bounds_and_trailer(self):
        path = self.run / "A_1.Raw8"
        compact = path.read_bytes()
        for size in (0, 3789):
            with self.subTest(trailer=size):
                data = bytearray(compact + bytes(size))
                struct.pack_into("<I", data, 6, len(data) - 16)
                path.write_bytes(data)
                self.assertEqual(list(read_raw8(path, self.run).intensities), [10, 20, 30])
                # The declared total length still agrees with the actual file.
                for last in (1, 3):
                    struct.pack_into("<H", data, 91, last)
                    path.write_bytes(data)
                    with self.assertRaisesRegex(ValueError, "pixel count"):
                        read_raw8(path, self.run)
        # Instrument-sized example with a non-empty opaque trailer.
        path = self.run / "C_1.Raw8"
        fixture(path, "C", range(2048), range(-1024, 1024))
        damaged = bytearray(path.read_bytes() + b"X" * 3789)
        struct.pack_into("<I", damaged, 6, len(damaged) - 16)
        path.write_bytes(damaged)
        scan = read_raw8(path, self.run)
        self.assertEqual(len(scan.wavelengths), 2048)
        self.assertEqual(list(scan.intensities), list(range(-1024, 1024)))
        struct.pack_into("<H", damaged, 91, 2046)
        path.write_bytes(damaged)
        with self.assertRaisesRegex(ValueError, "pixel count"):
            read_raw8(path, self.run)

    def test_invalid_layout_in_later_scan_cannot_publish(self):
        path = self.run / "B_7.Raw8"
        data = bytearray(path.read_bytes())
        struct.pack_into("<H", data, 91, 1)
        path.write_bytes(data)
        result = convert(self.batch(), ignore, ignore)
        self.assertIn("pixel count", result)
        self.assertIn("4 failed", result)
        self.assertFalse(list(self.dest.iterdir()))

    def test_writer_header_and_pixel_errors_rejected_in_both_formats(self):
        self.settings.layouts = ("avasoft",)
        original = writers.table
        for fault in ("metadata", "id", "channel", "wavelength", "intensity", "order"):
            def corrupt(*args):
                head, rows = original(*args)
                rows = list(rows)
                if fault == "metadata":
                    next(row for row in head if row[0] == "Filename-->")[2] = "wrong.Raw8"
                elif fault == "id":
                    head[-1][-1] = "Scan_9999"
                elif fault == "channel":
                    rows[0][1] = "B"
                elif fault == "wavelength":
                    rows[0][0] += 0.00001
                elif fault == "intensity":
                    rows[-1][-1] += 0.00001
                else:
                    rows.reverse()
                return head, iter(rows)

            with self.subTest(fault=fault), patch("raw8.writers.table", corrupt):
                result = convert(self.batch(), ignore, ignore)
                self.assertIn("Excel verification failed", result)
                self.assertIn("CSV verification failed", result)
                self.assertIn("2 failed", result)
                self.assertNotIn("verified by full readback", result)
                self.assertFalse(list(self.dest.iterdir()))

    def test_valid_zip_with_modified_sheet_or_workbook_is_rejected(self):
        self.settings.method = "separate"
        self.settings.formats = ("xlsx",)
        self.settings.layouts = ("analysis",)
        for member, before, after in (
                ("xl/workbook.xml", b"B_01", b"X_01"),
                ("xl/_rels/workbook.xml.rels", b"sheet2.xml", b"sheet1.xml"),
                ("xl/worksheets/sheet2.xml", b"Scan_0007", b"Scan_0008"),
                ("xl/worksheets/sheet2.xml", b"<v>60.25</v>", b"<v>60.26</v>"),
                ("xl/worksheets/sheet2.xml", b'r="B2"', b'r="C2"'),
                ("xl/worksheets/sheet2.xml", b"</sheetData>", b'<row r="5"/></sheetData>')):
            def corrupt(target, *args):
                writers.write_workbook(target, *args)
                target.seek(0)
                with ZipFile(target) as book:
                    parts = {name: book.read(name) for name in book.namelist()}
                self.assertIn(before, parts[member])
                parts[member] = parts[member].replace(before, after, 1)
                target.seek(0)
                target.truncate()
                with ZipFile(target, "w") as book:
                    for name, content in parts.items():
                        book.writestr(name, content)

            with self.subTest(member=member, before=before), patch("raw8.jobs.write_workbook", corrupt):
                result = convert(self.batch(), ignore, ignore)
                self.assertIn("Excel verification failed", result)
                self.assertFalse(list(self.dest.iterdir()))

    def test_conflict_in_review_and_after_review(self):
        batch = self.batch()
        target = batch.jobs[0].outputs[-1].path
        target.write_bytes(b"previous run")
        with self.assertRaises(OutputConflict):
            self.batch()
        result = convert(batch, ignore, ignore)
        self.assertIn("Conflicting file", result)
        self.assertEqual(list(self.dest.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"previous run")

    def test_existing_companion_is_detected_even_if_unchecked(self):
        self.settings.method = "separate"
        self.settings.formats = ("csv",)
        self.settings.layouts = ("analysis",)
        (self.dest / "log_avasoft.xlsx").write_bytes(b"old")
        with self.assertRaises(OutputConflict):
            self.batch()

    def test_partial_batch_across_different_folders(self):
        other = self.root / "second"
        other.mkdir()
        fixture(other / "A_1.Raw8", "A", [1, 2], [1, 2])
        self.assertIn("4 saved", convert(self.batch(), ignore, ignore))
        self.runs.extend(discover(other)[0])
        with self.assertRaises(OutputConflict):
            self.batch()
        self.assertFalse(list(self.dest.glob("second*")))

    def test_conflict_during_verification_stops_before_publication(self):
        batch = self.batch()
        target = batch.jobs[0].outputs[-1].path

        def progress(event):
            if getattr(event.operation, "key", "") == "progress.verify" and not target.exists():
                target.write_bytes(b"other run")

        result = convert(batch, ignore, progress)
        self.assertIn("Conflicting file", result)
        self.assertEqual(list(self.dest.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"other run")

    def test_excel_readback_is_cancellable(self):
        verifying = False

        def progress(event):
            nonlocal verifying
            if getattr(event.operation, "key", "") == "progress.verify":
                verifying = True

        def check():
            if verifying:
                raise Cancelled()

        self.assertIn("cancelled", convert(self.batch(), check, progress))
        self.assertTrue(verifying)
        self.assertFalse(list(self.dest.iterdir()))
