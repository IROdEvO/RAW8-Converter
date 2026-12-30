"""User-run, synthetic-only tests. No desktop dependencies required."""

import csv
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from make_demo_data import fixture
from raw8.jobs import Cancelled, Settings, convert, detector_differences, prepare
from raw8.merger import plan_pixels
from raw8.reader import discover, discover_selected, input_scope, read_raw8


def ignore(*args):
    pass


class ConversionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "实验 A" / "Run"
        self.run.mkdir(parents=True)
        for n in (10, 2):
            fixture(self.run / f"A_{n}.Raw8", "A", [1, 2, 3], [n, n + 0.25, n + 0.5])
            fixture(self.run / f"B_{n}.RAW8", "B", [2, 2.5, 4], [n*2, n*3, n*4])
        self.settings = Settings(self.root, ("xlsx", "csv"), layouts=("avasoft", "analysis"))

    def jobs(self):
        runs, warnings = discover(self.root)
        self.assertFalse(warnings)
        return prepare(runs, self.settings)[0]

    def test_separate_export_and_rerun(self):
        jobs = self.jobs()
        self.assertEqual(len(jobs.jobs[0].outputs), 6)
        self.assertIn("6 saved", convert(jobs, ignore, ignore))
        with ZipFile(self.root / "Run_avasoft.xlsx") as book:
            sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(sheet.find("{*}dimension").get("ref"), "A1:C9")
            self.assertEqual(sheet.find(".//{*}c[@r='B1']/{*}is/{*}t").text, "A_2.Raw8")
            self.assertIsNone(sheet.find(".//{*}c[@r='C6']"))
            self.assertEqual(sheet.find(".//{*}c[@r='A7']").get("s"), "1")
            self.assertEqual(float(sheet.find(".//{*}c[@r='C8']/{*}v").text), 10.25)
        with (self.root / "Run_A_avasoft.csv").open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
            self.assertEqual(rows[1], ["Mode/Unit-->", "", ""])
            self.assertEqual(float(rows[7][1]), 2.25)
        self.assertEqual(self.jobs().jobs, [])

    def test_merged_values(self):
        self.settings.method = "auto"
        self.assertIn("4 saved", convert(self.jobs(), ignore, ignore))
        with (self.root / "Run_merged_analysis.csv").open(newline="", encoding="utf-8") as f:
            header, *rows = csv.reader(f)
        self.assertEqual(header, ["Wavelength [nm]", "Scan_0002", "Scan_0010"])
        self.assertEqual(rows, [["1.0", "2.0", "10.0"], ["2.0", "2.25", "10.25"],
                                ["4.0", "8.0", "40.0"]])

    def test_analysis_xlsx_matches_csv(self):
        self.settings.method = "next"
        self.settings.layouts = ("analysis",)
        self.assertIn("2 saved", convert(self.jobs(), ignore, ignore))
        with (self.root / "Run_merged_analysis.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["Wavelength [nm]", "Scan_0002", "Scan_0010"])
        with ZipFile(self.root / "Run_merged_analysis.xlsx") as book:
            sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(sheet.find("{*}dimension").get("ref"), "A1:C5")
            written = sheet.findall(".//{*}row")
            self.assertEqual([t.text for t in written[0].findall(".//{*}t")], rows[0])
            self.assertEqual([[float(v.text) for v in row.findall(".//{*}v")] for row in written[1:]],
                             [list(map(float, row)) for row in rows[1:]])

    def test_mirrored_output_and_index(self):
        out = self.root / "Exports"
        out.mkdir()
        self.settings = Settings(out, ("xlsx",), source_root=self.root, index=True)
        batch = self.jobs()
        self.assertFalse((out / "实验 A").exists())
        target = out / "实验 A" / "Run_avasoft.xlsx"
        self.assertEqual(batch.jobs[0].outputs[0].path, target)
        events = []
        self.assertIn("1 saved", convert(batch, ignore, events.append))
        self.assertTrue(target.exists())
        self.assertTrue((self.run / "A_2.Raw8").exists())
        self.assertEqual(events[-1].overall, 1)
        self.assertEqual(events[-1].folder, 1)
        self.assertEqual([e.overall for e in events], sorted(e.overall for e in events))
        with (out / "conversion_index.csv").open(encoding="utf-8", newline="") as f:
            header, record = list(csv.reader(f))
        self.assertEqual(record[:2], [str(self.run), str(target)])
        self.assertEqual(record[header.index("Status")], "Saved")
        self.settings.keep_folder = True
        self.assertEqual(self.jobs().jobs[0].outputs[0].path, out / "实验 A" / "Run" / "Run_avasoft.xlsx")
        self.settings.organization = "prefix"
        self.assertEqual(self.jobs().jobs[0].outputs[0].path, out / "实验 A_Run_avasoft.xlsx")
        self.settings.organization = "flat"
        self.assertEqual(self.jobs().jobs[0].outputs[0].path, out / "Run_avasoft.xlsx")

    def test_identical_log_names_and_flat_collisions(self):
        other = self.root / "Sample B" / "Run"
        other.mkdir(parents=True)
        fixture(other / "A_0001.Raw8", "A", [1, 2], [3, 4])
        self.settings = Settings(self.root, ("xlsx",), source_root=self.root)
        batch = self.jobs()
        self.assertEqual(len({job.outputs[0].path for job in batch.jobs}), 2)
        self.settings.organization = "flat"
        with self.assertRaisesRegex(ValueError, "Duplicate output"):
            self.jobs()

    def test_multiple_selected_subjects_only(self):
        first = self.run.parent
        second = self.root / "Subject B"
        other = second / "Before" / "Run"
        other.mkdir(parents=True)
        fixture(other / "A_0001.Raw8", "A", [1, 2], [3, 4])
        # Neither a direct acquisition in the parent nor an unselected sibling belongs.
        fixture(self.root / "A_0001.Raw8", "A", [1, 2], [5, 6])
        ignored = self.root / "Subject C"
        ignored.mkdir()
        fixture(ignored / "A_0002.Raw8", "A", [1, 2], [7, 8])
        out = self.root / "Exports"
        out.mkdir()

        anchor, roots = input_scope((second, first, second))
        self.assertEqual(anchor, self.root)
        self.assertEqual(len(roots), 2)
        self.assertEqual(input_scope((first, second))[1], roots)
        runs, warnings = discover_selected(roots)
        self.assertFalse(warnings)
        self.assertEqual({r.folder for r in runs}, {self.run, other})
        settings = Settings(out, ("xlsx",), method="next", source_root=anchor)
        batch, _ = prepare(runs, settings)
        self.assertIn("2 saved", convert(batch, ignore, ignore))
        self.assertTrue((out / first.name / "Run_merged_avasoft.xlsx").is_file())
        self.assertTrue((out / second.name / "Before" / "Run_merged_avasoft.xlsx").is_file())
        self.assertFalse((out / ignored.name).exists())
        settings.keep_folder = True
        subset, _ = prepare([r for r in runs if r.folder == other], settings)
        self.assertEqual(subset.jobs[0].outputs[0].path,
                         out / second.name / "Before" / "Run" / "Run_merged_avasoft.xlsx")

    def test_single_root_and_direct_sibling_acquisitions(self):
        anchor, roots = input_scope((self.run,))
        self.assertEqual(anchor, self.run)
        self.assertEqual(discover_selected(roots)[0][0].folder, self.run)
        other = self.run.parent / "Run_02"
        other.mkdir()
        fixture(other / "A_1.Raw8", "A", [1, 2], [1, 2])
        anchor, roots = input_scope((self.run, other))
        runs, _ = discover_selected(roots)
        settings = Settings(self.root, ("xlsx",), source_root=anchor)
        batch, _ = prepare(runs, settings)
        self.assertEqual({j.outputs[0].path for j in batch.jobs},
                         {self.root / "Run_avasoft.xlsx", self.root / "Run_02_avasoft.xlsx"})
        with self.assertRaises(ValueError):
            input_scope((self.run.parent, self.run))
        with self.assertRaises(ValueError):
            input_scope(())

    def test_unsafe_mirrored_parent_and_empty_layouts(self):
        out = self.root / "Exports"
        out.mkdir()
        (out / "实验 A").write_text("occupied", encoding="utf-8")
        self.settings = Settings(out, ("csv",), source_root=self.root)
        with self.assertRaises(ValueError):
            self.jobs()
        self.settings.layouts = ()
        with self.assertRaisesRegex(ValueError, "data structure"):
            self.jobs()

    def test_detector_absent_for_whole_folder_warns_without_changing_data(self):
        other = self.root / "Other"
        other.mkdir()
        fixture(other / "A_2.Raw8", "A", [1, 2, 3], [21, 22, 23])
        runs, _ = discover(self.root)
        self.assertEqual(detector_differences(runs), {other: ("B",)})
        self.assertEqual(detector_differences([r for r in runs if r.folder == other]), {})
        options = Settings(self.root, ("csv",), method="next", layouts=("analysis",), index=True)
        batch, report = prepare(runs, options)
        self.assertIn("Detector sets differ", report)
        self.assertIn("Found in other selected folders only — B", report)
        self.assertIn("2 saved", convert(batch, ignore, ignore))
        self.assertIn("Found in other selected folders only — B",
                      batch.index_path.read_text(encoding="utf-8"))
        with (self.root / "Other_merged_analysis.csv").open(encoding="utf-8", newline="") as f:
            self.assertEqual(list(csv.reader(f)), [
                ["Wavelength [nm]", "Scan_0002"], ["1.0", "21.0"],
                ["2.0", "22.0"], ["3.0", "23.0"]])

    def test_different_serials_with_equal_channel_counts(self):
        other = self.root / "Other"
        other.mkdir()
        for serial in ("A", "C"):
            fixture(other / f"{serial}_2.Raw8", serial, [1, 2, 3], [21, 22, 23])
        runs, _ = discover(self.root)
        self.assertEqual(detector_differences(runs), {self.run: ("C",), other: ("B",)})

    def test_whole_acquisition_with_incomplete_scans(self):
        fixture(self.run / "A_3.Raw8", "A", [1, 2, 3], [3, 4, 5])
        job = self.jobs().jobs[0]
        self.assertEqual(job.ids, (2, 3, 10))
        self.assertEqual(tuple(job.files["A"]), (2, 3, 10))
        self.assertEqual(tuple(job.files["B"]), (2, 10))
        self.settings.method = "auto"
        with self.assertRaises(ValueError):
            self.jobs()
        self.settings.exclude = True
        self.assertEqual(self.jobs().jobs[0].ids, (2, 10))

    def test_channel_boundaries(self):
        grids = {"A": (1, 2, 3), "B": (2, 2.5, 4)}
        self.assertEqual(plan_pixels(grids, "keep").size, 6)
        join = next(iter(plan_pixels(grids, "auto").cuts))
        self.assertEqual(plan_pixels(grids, "manual", {join: 2}).size, 4)
        self.assertEqual(plan_pixels({"A": (1, 2), "B": (2, 4)}, "auto").size, 3)
        self.assertTrue(plan_pixels({"A": (1, 2), "B": (3, 4)}, "auto").notes)
        for bad in ({"A": (1, 5), "B": (2, 3)}, {"A": (1, 4), "B": (2, 5), "C": (3, 6)}):
            with self.assertRaises(ValueError):
                plan_pixels(bad, "auto")

    def test_excel_workflow_and_manual_first_sample(self):
        # The displayed value 450.126 is rounded. Use the calibration value for the join.
        start = 450.125732421875
        grids = {"CH3": (start, 450.625, 700.0),
                 "CH2": (449.875, 450.375, 470.0)}
        prefer = plan_pixels(grids, "next")
        join, = prefer.cuts
        self.assertEqual(prefer.cuts[join], start)
        self.assertEqual(prefer.rows(grids), [
            (449.875, "CH2", 0), (start, "CH3", 0),
            (450.625, "CH3", 1), (700.0, "CH3", 2)])
        custom = plan_pixels(grids, "manual", {join: start})
        self.assertEqual(custom.pixels["CH3"].start, 1)
        preset = plan_pixels(grids, "manual", {join: "next"})
        self.assertEqual(preset.rows(grids), prefer.rows(grids))
        self.assertEqual(preset.rule(join), prefer.rule(join))
        self.assertEqual(plan_pixels(grids, "previous").pixels["CH3"].start, 2)

    def test_manual_mixed_rules_and_middle_channel(self):
        grids = {"CH4": (7, 8, 10), "CH2": (1, 3, 4), "CH3": (3, 4, 6, 7, 8)}
        first, second = plan_pixels(grids, "auto").cuts
        for method in ("next", "previous"):
            manual = plan_pixels(grids, "manual", {first: method, second: method})
            self.assertEqual(manual.rows(grids), plan_pixels(grids, method).rows(grids))
        mixed = plan_pixels(grids, "manual", {first: "next", second: "previous"})
        self.assertEqual(mixed.pixels, {"CH2": range(1), "CH3": range(5), "CH4": range(2, 3)})
        self.assertEqual(plan_pixels(grids, "next").pixels["CH3"], range(3))
        self.assertEqual(plan_pixels(grids, "previous").pixels["CH3"], range(2, 5))
        with self.assertRaises(ValueError):
            plan_pixels(grids, "manual", {first: 1, second: "next"})

    def test_touching_endpoints_and_true_gaps(self):
        grids = {"A": (1, 2), "B": (2, 3), "C": (5, 6)}
        for method, owner in [("next", "B"), ("previous", "A"), ("auto", "A")]:
            plan = plan_pixels(grids, method)
            self.assertEqual([s for wave, s, _ in plan.rows(grids) if wave == 2], [owner])
            self.assertEqual(plan.pixels["C"], range(2))
            self.assertTrue(plan.notes)
        self.assertEqual(plan_pixels(grids, "keep").size, 6)

    def test_next_channel_intensity_and_metadata(self):
        self.settings.method = "next"
        jobs = self.jobs()
        self.assertIn("4 saved", convert(jobs, ignore, ignore))
        with (self.root / "Run_merged_analysis.csv").open(newline="", encoding="utf-8") as f:
            header, *rows = csv.reader(f)
        self.assertEqual(rows[1], ["2.0", "4.0", "20.0"])
        with (self.root / "Run_merged_avasoft.csv").open(newline="", encoding="utf-8") as f:
            meta = list(csv.reader(f))
        self.assertEqual(meta[0], ["Overlap method", "Prefer next channel"])
        self.assertEqual(meta[1][0], "A < cut, B >= cut")
        full_header = [header[0], "Channel", *header[1:]]
        first = meta.index(full_header) + 1
        self.assertEqual(meta[first+1][1], "B")
        self.assertEqual([[r[0], *r[2:]] for r in meta[first:]], rows)
        with ZipFile(self.root / "Run_merged_avasoft.xlsx") as book:
            sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(sheet.find(".//{*}c[@r='A2']/{*}is/{*}t").text, meta[1][0])
            n = first + 2
            self.assertEqual(sheet.find(f".//{{*}}c[@r='B{n}']/{{*}}is/{{*}}t").text, "B")
            self.assertEqual(float(sheet.find(f".//{{*}}c[@r='C{n}']/{{*}}v").text), 4.0)

    def test_corrupt_and_changed_grid(self):
        self.settings.layouts = ("avasoft",)
        path = self.run / "A_10.Raw8"
        jobs = self.jobs()
        path.unlink()
        fixture(path, "A", [1, 2, 3.5], [1, 2, 3])
        self.assertIn("Calibration", convert(jobs, ignore, ignore))
        path.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            read_raw8(path, self.run)
        self.assertFalse((self.root / "Run_avasoft.xlsx").exists())

    def test_no_overwrite_after_review_and_cancel(self):
        self.settings.layouts = ("avasoft",)
        jobs = self.jobs()
        target = self.root / "Run_avasoft.xlsx"
        target.write_bytes(b"keep")
        convert(jobs, ignore, ignore)
        self.assertEqual(target.read_bytes(), b"keep")

        def stop():
            raise Cancelled()

        self.assertIn("cancelled", convert(jobs, stop, ignore))
        self.assertFalse(list(self.root.glob(".raw8-*.tmp")))


if __name__ == "__main__":
    unittest.main()
