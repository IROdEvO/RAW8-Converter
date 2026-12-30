"""Stream a saved CSV and compare its fields with an independent RAW8 table."""

import csv
from io import TextIOWrapper
from itertools import zip_longest

from .audit_xlsx import column


def check_csv(stream, sheet, result, error, check, progress):
    height = len(sheet.headers) + len(sheet.pixels)
    with TextIOWrapper(stream, encoding="utf-8", newline="") as text:
        reader = csv.reader(text, strict=True)
        for n, (expected, found) in enumerate(zip_longest(sheet.rows(), reader), 1):
            check()
            progress(min(n / height, 1))
            if expected is None:
                error(sheet.name, f"A{n}", "end of file", "extra row")
                continue
            if found is None:
                error(sheet.name, f"A{n}", "data row", "<missing row>")
                continue
            for i, (wanted, actual) in enumerate(zip(expected, found), 1):
                # CSV retains the exact float literal, including .0 and negative zero.
                literal = "" if wanted is None else str(wanted)
                result.values += 1
                if actual != literal:
                    error(sheet.name, column(i) + str(n), wanted, actual or "<blank>")
            for i in range(len(found), len(expected)):
                error(sheet.name, column(i + 1) + str(n), expected[i], "<missing field>")
            for i in range(len(expected), len(found)):
                error(sheet.name, column(i + 1) + str(n), "no field", found[i] or "<blank>")
