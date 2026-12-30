"""Fault injection on temporary synthetic files only."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from compare_exports import compare
from make_demo_data import fixture
from raw8.jobs import Cancelled, Settings, convert, prepare
from raw8.reader import discover, read_raw8, source_stamp
from raw8.resources import CapacityError
from raw8.writers import write_csv


def ignore(*args):
    pass


class Safeguards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "input"
        self.run.mkdir()
        self.path = self.run / "CH2_1.Raw8"
        fixture(self.path, "CH2", [400.25, 450.50], [-26, 72])
        self.runs, _ = discover(self.run)
        self.dest = self.root / "out"
        self.dest.mkdir()
        self.settings = Settings(self.dest, ("csv",), layouts=("analysis",))

    def batch(self):
        return prepare(self.runs, self.settings)[0]

    def test_windows_path_and_handle_can_report_different_ctimes(self):
        info = self.path.lstat()
        reviewed = source_stamp(self.path)
        fields = dict(st_dev=info.st_dev, st_ino=info.st_ino, st_size=info.st_size,
                      st_mtime_ns=info.st_mtime_ns, st_birthtime_ns=getattr(info, "st_birthtime_ns", None),
                      st_ctime_ns=info.st_ctime_ns + 100)
        handle = SimpleNamespace(**fields)
        with patch("raw8.reader.WINDOWS", True):
            with patch("raw8.reader.os.fstat", return_value=handle):
                scan = read_raw8(self.path, self.run, reviewed)
                self.assertEqual(list(scan.intensities), [-26, 72])
            changed = SimpleNamespace(**{**fields, "st_ctime_ns": handle.st_ctime_ns + 1})
            with patch("raw8.reader.os.fstat", side_effect=[handle, changed]):
                with self.assertRaisesRegex(ValueError, "inconsistent during reading"):
                    read_raw8(self.path, self.run, reviewed)
            replaced = SimpleNamespace(**{**fields, "st_ino": handle.st_ino + 1})
            with patch("raw8.reader.os.fstat", return_value=replaced):
                with self.assertRaisesRegex(ValueError, "inconsistent during reading"):
                    read_raw8(self.path, self.run, reviewed)

    def test_csv_mismatch_never_published(self):
        for fault in ("wrong number", "wrong header", "extra", "truncated"):
            def corrupt(target, *args):
                write_csv(target, *args)
                target.flush()
                path = Path(target.name)
                original = path.read_bytes()
                changed = {
                    "wrong number": original.replace(b"72.0", b"73.0"),
                    "wrong header": original.replace(b"Scan_0001", b"Scan_0002"),
                    "extra": original + b"1,2\r\n",
                    "truncated": original[:-1],
                }[fault]
                self.assertNotEqual(original, changed)
                path.write_bytes(changed)

            with self.subTest(fault=fault), patch("raw8.jobs.write_csv", corrupt):
                result = convert(self.batch(), ignore, ignore)
                self.assertIn("CSV verification failed", result)
                self.assertFalse(list(self.dest.iterdir()))

    def test_valid_zip_with_no_worksheet_is_rejected(self):
        def incomplete(target, *args):
            with ZipFile(target, "w") as book:
                book.writestr("xl/workbook.xml", "<workbook/>")

        self.settings.formats = ("xlsx",)
        with patch("raw8.jobs.write_workbook", incomplete):
            self.assertIn("Excel verification failed", convert(self.batch(), ignore, ignore))
        self.assertFalse(list(self.dest.iterdir()))

    def test_space_at_review_and_during_conversion(self):
        self.settings.formats = ("xlsx", "csv")
        with patch("raw8.resources.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            with self.assertRaises(CapacityError):
                self.batch()
        batch = self.batch()
        with patch("raw8.resources.shutil.disk_usage",
                   side_effect=[SimpleNamespace(free=10**9), SimpleNamespace(free=0)]):
            result = convert(batch, ignore, ignore)
        self.assertIn("1 saved", result)
        self.assertIn("insufficient destination space", result)
        self.assertEqual(list(self.dest.iterdir()), [batch.jobs[0].outputs[0].path])

    def test_read_only_comparison_detects_data_change(self):
        baseline = self.root / "reference"
        baseline.mkdir()
        for dest, compression in ((baseline, 0), (self.dest, 8)):
            with ZipFile(dest / "table.xlsx", "w", compression=compression) as workbook:
                workbook.writestr("xl/worksheets/sheet1.xml", "<v>72</v>")
            (dest / "table.csv").write_bytes(b"450.50,72.0\r\n")
            (dest / "conversion_index.csv").write_text(str(dest), encoding="utf-8")
        self.assertEqual(compare(baseline, self.dest), 2)
        with ZipFile(self.dest / "table.xlsx", "w") as workbook:
            workbook.writestr("xl/worksheets/sheet1.xml", "<v>73</v>")
        with self.assertRaisesRegex(ValueError, "sheet1.xml"):
            compare(baseline, self.dest)
        (self.dest / "table.csv").write_bytes(b"450.50,73.0\r\n")
        with self.assertRaisesRegex(ValueError, "table.csv"):
            compare(baseline, self.dest)

    def test_memory_guard_preserves_selection(self):
        batch = self.batch()
        with patch("raw8.resources.available_memory", return_value=1):
            self.assertIn("additional memory", convert(batch, ignore, ignore))
        self.assertFalse(list(self.dest.iterdir()))
        self.assertEqual(batch.jobs[0].ids, (1,))

    def test_changed_scope_with_same_calibration(self):
        batch = self.batch()
        info = self.path.stat()
        data = bytearray(self.path.read_bytes())
        data[328 + 8] ^= 1
        self.path.write_bytes(data)
        os.utime(self.path, ns=(info.st_atime_ns, info.st_mtime_ns + 10**10))
        self.assertIn("changed during or after review", convert(batch, ignore, ignore))
        self.assertFalse(list(self.dest.iterdir()))

    def test_replaced_destination(self):
        batch = self.batch()
        self.dest.rename(self.root / "old")
        self.dest.mkdir()
        self.assertIn("changed unexpectedly", convert(batch, ignore, ignore))
        self.assertFalse(list(self.dest.iterdir()))
        self.assertFalse(list((self.root / "old").iterdir()))

    def test_old_temp_is_preserved_and_review_can_be_cancelled(self):
        leftover = self.dest / ".raw8-other.tmp"
        leftover.write_bytes(b"leave in place")
        _, report = prepare(self.runs, self.settings)
        self.assertIn(leftover.name, report)

        def stop():
            raise Cancelled()

        with self.assertRaises(Cancelled):
            prepare(self.runs, self.settings, stop)
        self.assertEqual(leftover.read_bytes(), b"leave in place")

    def test_cancel_during_verification(self):
        verifying = False

        def update(event):
            nonlocal verifying
            if getattr(event.operation, "key", "") == "progress.verify":
                verifying = True

        def check():
            if verifying:
                raise Cancelled()

        self.assertIn("cancelled", convert(self.batch(), check, update))
        self.assertFalse(list(self.dest.iterdir()))
