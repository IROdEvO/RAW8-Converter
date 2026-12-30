"""Read the source arrays directly. Do not reuse the app's reader or trim logic."""

import csv
import struct
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from make_demo_data import fixture
from raw8.jobs import Settings, convert, prepare
from raw8.merger import overlaps
from raw8.reader import discover


def source(path):
    raw = path.read_bytes()
    first, last = struct.unpack_from("<HH", raw, 89)
    count = last - first + 1
    return (struct.unpack_from(f"<{count}f", raw, 328),
            struct.unpack_from(f"<{count}f", raw, 328 + 4 * count))


def worksheet(path, number=1):
    with ZipFile(path) as archive:
        sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))
    result = []
    for row in sheet.findall(".//{*}row"):
        result.append(["".join(cell.itertext()) for cell in row.findall("{*}c")])
    return result


def exported(path, number=1):
    if path.suffix == ".xlsx":
        return worksheet(path, number)
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream, strict=True))


class SourceFidelityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "log"
        self.run.mkdir()

    def test_source_pixels_across_methods_and_formats(self):
        grids = {"CH2": [400.25, 450.0, 451.0, 470.0],
                 "CH3": [450.5, 465.0, 470.001, 680, 688],
                 "CH4": [680, 684, 700]}
        raw = {}
        for serial, grid in grids.items():
            for n in (700, 2, 29):
                path = self.run / f"{serial}_{n}.Raw8"
                base = int(serial[-1]) * 10000 + n
                fixture(path, serial, grid, [(-1)**i * (base + i + 0.123456) for i in range(len(grid))])
                # Give dark and reference arrays distinct, nonzero values.
                # An offset error or an unintended subtraction must fail.
                with path.open("r+b") as stream:
                    stream.seek(328 + 8 * len(grid))
                    for extra in (123.5, 321.5):
                        stream.write(struct.pack("<f", extra) * len(grid))
                raw[serial, n] = source(path)

        runs, warnings = discover(self.run)
        self.assertFalse(warnings)
        joins, _ = overlaps(runs[0].grids)
        # Explicit detector-local pixel numbers. The equal 680 nm sample
        # belongs to CH4 for "next", CH3 for "previous", and both for "keep".
        retained = {
            "next": ([0, 1], [0, 1, 2], [0, 1, 2]),
            "previous": ([0, 1, 2, 3], [2, 3, 4], [2]),
            "auto": ([0, 1, 2], [1, 2, 3], [2]),
            "manual": ([0, 1, 2], [1, 2, 3], [1, 2]),
            "keep": (range(4), range(5), range(3)),
            "separate": (range(4), range(5), range(3)),
        }
        for method, groups in retained.items():
            dest = self.root / method
            dest.mkdir()
            settings = Settings(dest, ("csv", "xlsx"), layouts=("avasoft", "analysis"),
                                method=method,
                                manual=dict(zip(joins, (454.0, 682.0))), manual_grids=runs[0].grids)
            batch, _ = prepare(runs, settings)
            result = convert(batch, lambda: None, lambda event: None)
            outputs = batch.jobs[0].outputs
            self.assertEqual(len(outputs), 8 if method == "separate" else 4)
            self.assertIn(f"{len(outputs)} saved", result)
            self.assertIn("Excel workbooks verified by full readback", result)
            self.assertIn("Data CSV files verified by full readback", result)
            pixels = sorted((raw[s, 2][0][i], s, i)
                            for s, indices in zip(grids, groups) for i in indices)
            for output in outputs:
                sheets = list(grids) if method == "separate" and output.kind == "xlsx" else [output.serial]
                for number, serial in enumerate(sheets, 1):
                    with self.subTest(method=method, path=output.path.name, sheet=number):
                        table = exported(output.path, number)
                        offset = next(i for i, row in enumerate(table) if row[0] == "Wavelength [nm]")
                        labelled = serial is None and output.layout == "avasoft"
                        if serial and output.layout == "avasoft":
                            self.assertEqual(table[0][1:], [f"{serial}_{n}.Raw8" for n in (2, 29, 700)])
                        else:
                            self.assertEqual(table[offset][1 + labelled:], ["Scan_0002", "Scan_0029", "Scan_0700"])
                        expected = [(w, s, i) for w, s, i in pixels if not serial or s == serial]
                        values = table[offset + 1:]
                        self.assertEqual(len(expected), len(values))
                        for row, (wave, detector, i) in zip(values, expected):
                            self.assertEqual(len(row), 5 if labelled else 4)
                            if labelled:
                                self.assertEqual(row[1], detector)
                            self.assertEqual(float(row[0]), wave)
                            self.assertEqual([float(v) for v in row[-3:]],
                                             [raw[detector, n][1][i] for n in (2, 29, 700)])

    def test_whole_acquisitions_keep_every_detection_column(self):
        for size in (500, 700, 900):
            folder = self.run / str(size)
            folder.mkdir()
            for n in range(1, size + 1):
                fixture(folder / f"CH2_{n}.Raw8", "CH2", [400.25, 450.0], [n, -n / 4])
        runs, warnings = discover(self.run)
        self.assertFalse(warnings)
        options = Settings(self.root, ("xlsx", "csv"), layouts=("analysis",))
        batch, _ = prepare(runs, options)
        self.assertEqual(len(batch.jobs), 3)
        self.assertIn("6 saved", convert(batch, lambda: None, lambda event: None))
        for job in batch.jobs:
            ids = range(1, int(job.run.folder.name) + 1)
            self.assertEqual(job.ids, tuple(ids))
            for output in job.outputs:
                header, first, second = exported(output.path)
                self.assertEqual(header[1:], [f"Scan_{n:04d}" for n in ids])
                self.assertEqual(list(map(float, first[1:])), list(ids))
                self.assertEqual(list(map(float, second[1:])), [-n / 4 for n in ids])
