"""Offline checks for translation catalogs and whole-folder exports."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path
from string import Formatter
from unittest.mock import patch
from zipfile import ZipFile

from make_demo_data import fixture
from raw8.jobs import Settings, convert, prepare
from raw8.localization import ENGLISH, LANGUAGES, Message, display, load_catalog, set_language, tr
from raw8.reader import discover


def fields(template):
    return Counter((key, spec, conversion)
                   for _, key, spec, conversion in Formatter().parse(template) if key is not None)


class LanguageTests(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.addCleanup(set_language, "en")

    def test_matching_catalogs(self):
        for code in LANGUAGES:
            translations = load_catalog(code)
            self.assertEqual(translations.keys(), ENGLISH.keys())
            for key, value in translations.items():
                with self.subTest(code=code, key=key):
                    self.assertTrue(value.strip())
                    self.assertEqual(fields(value), fields(ENGLISH[key]))

    def test_fallback_and_stored_diagnostics(self):
        with patch("raw8.localization.load_catalog", return_value={}):
            set_language("zh_CN")
            self.assertEqual(tr("app.about"), "About")
        self.assertEqual(set_language("unknown"), "en")
        issue = Message("read.serial", file="实验_2.Raw8")
        set_language("zh_CN")
        self.assertIn("序列号", display(ValueError(issue)))
        self.assertIn("实验_2.Raw8", display(issue))
        self.assertIn("Serial number", str(issue))

    def test_folder_controls_and_preview_are_translated(self):
        for code in LANGUAGES:
            set_language(code)
            for key in ("input.batchHelp", "input.filter", "channel.previewID", "channel.note"):
                self.assertEqual(tr(key), load_catalog(code)[key])

    def test_exports_and_index_ignore_ui_language(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / "采集 1"
            folder.mkdir()
            fixture(folder / "A_2.Raw8", "A", [1, 2, 3], [5, 6, 7])
            fixture(folder / "B_2.Raw8", "B", [2, 3, 4], [8, 9, 10])
            fixture(folder / "A_99.Raw8", "A", [1, 2, 3], [11, 12, 13])
            runs, warnings = discover(folder)
            self.assertFalse(warnings)
            exports = []
            for language in ("en", "zh_CN"):
                set_language(language)
                destination = root / language
                destination.mkdir()
                options = Settings(destination, ("xlsx", "csv"), method="next", index=True,
                                   layouts=("avasoft", "analysis"), exclude=True)
                batch, review = prepare(runs, options)
                self.assertIn(tr("method.next"), review)
                self.assertIn(tr("ids.excluded", ids="99"), review)
                events = []
                result = convert(batch, lambda: None, events.append)
                self.assertIn(tr("result.Saved"), display(result))
                self.assertIn(tr("progress.start"), display(events[0].operation))
                files = {}
                for path in destination.iterdir():
                    if path.suffix == ".xlsx":
                        # Compare worksheet and workbook contents without ZIP timestamps.
                        with ZipFile(path) as archive:
                            files[path.name] = {name: archive.read(name) for name in archive.namelist()}
                    elif path.name == "conversion_index.csv":
                        contents = path.read_text(encoding="utf-8")
                        self.assertIn("Excluded incomplete scans: 99", contents)
                        files[path.name] = contents.replace(str(destination), "DEST")
                    else:
                        files[path.name] = path.read_bytes()
                self.assertEqual(len(files), 5)
                exports.append(files)
            self.assertEqual(*exports)
            set_language("en")
            self.assertIn("4 saved", display(result))
