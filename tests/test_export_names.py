"""Synthetic regression checks for placement of configuration labels."""

import tempfile
import unittest
from dataclasses import replace
from itertools import product
from pathlib import Path
from zipfile import ZipFile

from make_demo_data import fixture
from raw8.destination import METHOD_NAMES, NAMING, ORGANIZATION, configuration_label, output_paths
from raw8.jobs import OutputConflict, Settings, convert, prepare
from raw8.localization import set_language
from raw8.merger import Join
from raw8.reader import discover


class ExportNameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.dest = root / "out"
        self.dest.mkdir()
        self.run = root / "Data" / "Group" / "Session 1" / "log_123"
        self.run.mkdir(parents=True)
        fixture(self.run / "CH2_2.Raw8", "CH2", [1, 2, 3], [21, 22, 23])
        fixture(self.run / "CH3_2.Raw8", "CH3", [2, 3, 4], [31, 32, 33])
        self.runs, _ = discover(self.run)
        self.options = Settings(self.dest, ("xlsx", "csv"), method="next",
                                layouts=("analysis",),
                                source_root=root / "Data", index=True)

    def test_partial_rerun_requires_fresh_destination(self):
        options = replace(self.options, naming="filename", method="separate",
                          formats=("xlsx",), layouts=("avasoft",), index=False)
        first, _ = prepare(self.runs, options)
        expected = self.dest / "Group/Session 1/log_123_Separate_AllScans_avasoft.xlsx"
        self.assertEqual(first.jobs[0].outputs[0].path, expected)
        self.assertIn("1 saved", convert(first, lambda: None, lambda update: None))
        options.layouts = ("avasoft", "analysis")
        original = expected.read_bytes()
        with self.assertRaises(OutputConflict):
            prepare(self.runs, options)
        self.assertEqual(expected.read_bytes(), original)
        self.assertFalse(expected.with_name("log_123_Separate_AllScans_analysis.xlsx").exists())
        fresh = self.dest / "new"
        fresh.mkdir()
        both, _ = prepare(self.runs, replace(options, destination=fresh))
        self.assertEqual(len(both.jobs[0].outputs), 2)
        self.assertFalse(both.skips)

    def test_layout_suffix_is_independent_of_other_export_choices(self):
        serials = ("CH2", "CH3")
        cuts = {Join("CH2", "CH3", 2.0, 3.0): 2.25}
        for method, naming, organization in product(METHOD_NAMES, NAMING, ORGANIZATION):
            with self.subTest(method=method, naming=naming, organization=organization):
                options = Settings(self.dest, ("xlsx", "csv"), method=method, naming=naming,
                                   organization=organization, source_root=self.options.source_root,
                                   manual=cuts, layouts=("avasoft", "analysis"))
                combined = list(output_paths(self.run, serials, options))
                self.assertEqual(len({out.path for out in combined}), 6 if method == "separate" else 4)
                for kind, layout in product(options.formats, options.layouts):
                    single = replace(options, formats=(kind,), layouts=(layout,))
                    outputs = list(output_paths(self.run, serials, single))
                    self.assertEqual(outputs, [out for out in combined
                                               if out.kind == kind and out.layout == layout])
                    detectors = serials if method == "separate" and kind == "csv" else (None,)
                    self.assertEqual(tuple(out.serial for out in outputs), detectors)
                    for out in outputs:
                        detector = f"_{out.serial}" if out.serial else ""
                        self.assertTrue(out.path.name.endswith(f"{detector}_{layout}.{kind}"))
                        self.assertEqual("_merged" in out.path.stem, method != "separate")

    def test_placement_preserves_data_and_merged_marker(self):
        expected = {
            "standard": "Group/Session 1/log_123_merged_analysis.xlsx",
            "filename": "Group/Session 1/log_123_merged_Next_AllScans_analysis.xlsx",
            "folder": "Next_AllScans/Group/Session 1/log_123_merged_analysis.xlsx",
        }
        reference = None
        for mode, relative in expected.items():
            with self.subTest(mode=mode):
                self.options.naming = mode
                batch, _ = prepare(self.runs, self.options)
                book, csv = batch.jobs[0].outputs
                self.assertEqual(book.path, self.dest / relative)
                self.assertEqual(csv.path, book.path.with_suffix(".csv"))
                self.assertFalse(book.path.exists())
                if mode == "folder":
                    self.assertFalse((self.dest / "Next_AllScans").exists())
                    self.assertEqual(batch.index_path, self.dest / "Next_AllScans/conversion_index.csv")
                result = convert(batch, lambda: None, lambda update: None)
                self.assertIn("2 saved", result)
                self.assertTrue(batch.index_path.exists())
                with ZipFile(book.path) as archive:
                    contents = csv.path.read_bytes(), {n: archive.read(n) for n in archive.namelist()}
                if reference is None:
                    reference = contents
                self.assertEqual(reference, contents)

    def test_scan_labels_are_independent_of_interface_language(self):
        options = self.options
        self.addCleanup(set_language, "en")
        for language in ("en", "zh_CN"):
            set_language(language)
            for mode in ("filename", "folder"):
                options.naming = mode
                self.assertEqual(configuration_label(options), "Next_AllScans")

    def test_chinese_and_english_plan_the_same_configuration_directory(self):
        self.addCleanup(set_language, "en")
        self.options.naming = "folder"
        folder = self.options.source_root / "样品甲" / "实验一"
        for language in ("en", "zh_CN"):
            set_language(language)
            outputs = list(output_paths(folder, ["CH2", "CH3"], self.options))
            self.assertEqual(outputs[0].path, self.dest / "Next_AllScans/样品甲/实验一_merged_analysis.xlsx")
            batch, _ = prepare(self.runs, self.options)
            self.assertEqual(batch.index_path, self.dest / "Next_AllScans/conversion_index.csv")

    def test_acquisition_name_is_retained_across_organizations(self):
        self.options.exclude = True
        self.options.naming = "filename"
        self.options.organization = "prefix"
        first = next(output_paths(self.run, ["CH2", "CH3"], self.options))
        self.assertEqual(first.path.name,
                         "Group_Session 1_log_123_merged_Next_AllScans_CompleteOnly_analysis.xlsx")
        self.options.method = "separate"
        self.options.naming = "folder"
        self.options.organization = "mirror"
        self.options.keep_folder = True
        files = list(output_paths(self.run, ["CH2", "CH3"], self.options))
        self.assertEqual(files[1].path, self.dest /
                         "Separate_AllScans/Group/Session 1/log_123/log_123_CH2_analysis.csv")
        self.assertNotIn("_merged", files[0].path.name)

    def test_manual_cuts_and_short_labels(self):
        options = self.options
        options.naming = "filename"
        options.method = "manual"
        join = Join("CH2", "CH3", 2.0, 3.0)
        options.manual = {join: 2.25}
        first = configuration_label(options)
        self.assertEqual(first, "Manual_CH2-CH3-2.25_AllScans")
        options.manual = {join: "next"}
        self.assertNotEqual(first, configuration_label(options))
        options.manual = {Join("SYNTHETU2", "SYNTHETU3", 450., 470.): 454.25,
                          Join("SYNTHETU3", "SYNTHETU4", 688., 695.): 690.5}
        short = configuration_label(options)
        self.assertRegex(short, r"^Manual_Cuts-[a-f0-9]{16}_AllScans$")
        options.manual[next(iter(options.manual))] = 455.0
        self.assertNotEqual(short, configuration_label(options))

    def test_path_limit_never_truncates(self):
        self.options.naming = "filename"
        long_folder = self.run.with_name("a" * 240)
        with self.assertRaises(ValueError):
            list(output_paths(long_folder, ["CH2"], self.options))
        self.options.destination = self.dest.joinpath(*(["deep" * 30] * 40))
        for naming in ("standard", "filename", "folder"):
            for organization in ("mirror", "flat", "prefix"):
                with self.subTest(naming=naming, organization=organization):
                    self.options.naming = naming
                    self.options.organization = organization
                    with self.assertRaisesRegex(ValueError, "output path is too long"):
                        list(output_paths(self.run, ["CH2"], self.options))
