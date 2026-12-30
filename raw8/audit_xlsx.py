"""Stream the actual workbook XML, independent of the export writer."""

import posixpath
import re
from decimal import Decimal
from itertools import zip_longest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
ADDRESS = re.compile(r"([A-Z]+)([1-9][0-9]*)")


def column(i):
    if i <= 26:
        return chr(64 + i)
    return column((i - 1) // 26) + chr(65 + (i - 1) % 26)


def text_content(element):
    return "".join(t.text or "" for t in element.iter(MAIN + "t"))


def stored(cell, strings):
    if cell.find(MAIN + "f") is not None:
        return "formula", "=" + (cell.findtext(MAIN + "f") or "")
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return "text", text_content(cell)
    value = cell.findtext(MAIN + "v")
    if value is None:
        return "blank", None
    if kind == "s":
        if not value.isdecimal() or int(value) >= len(strings):
            return "invalid", value
        return "text", strings[int(value)]
    return ("text" if kind == "str" else kind), value


def equal(expected, kind, value):
    if expected is None:
        return kind == "blank"
    if isinstance(expected, str):
        return kind == "text" and value == expected
    if kind != "n":
        return False
    if isinstance(expected, float) and expected.is_integer():
        expected = int(expected)
    # Compare the exact round-trip decimal. Do not round to display precision
    # or let a binary64 conversion swallow a changed last decimal digit.
    literal = str(expected)
    if literal == value:
        return True
    if not NUMBER.fullmatch(value) or len(value) > 128:
        return False
    actual = Decimal(value)
    return actual == Decimal(literal) and not (actual.is_zero() and actual.is_signed())


def compare_row(node, sheet, n, expected, letters, strings, result, error):
    cells = {}
    previous = 0
    for cell in node:
        addr = cell.get("r", "?")
        match = ADDRESS.fullmatch(addr)
        if cell.tag != MAIN + "c" or not match or match[2] != str(n):
            error(sheet, addr, "valid cell in row " + str(n), cell.tag + " " + addr)
            continue
        index = 0
        for char in match[1]:
            index = 26 * index + ord(char) - 64
        if index <= previous:
            error(sheet, addr, "unique cells in column order", "duplicate or out of order")
        previous = index
        if index > len(expected):
            error(sheet, addr, "no cell", stored(cell, strings)[1])
        else:
            cells[index] = cell
    for i, wanted in enumerate(expected, 1):
        if i not in cells:
            if wanted is not None:
                error(sheet, letters[i-1] + str(n), wanted, "<missing>")
            continue
        kind, found = stored(cells[i], strings)
        result.values += 1
        if not equal(wanted, kind, found):
            error(sheet, letters[i-1] + str(n), wanted, f"{kind} {found!r}")


def check_sheet(source, spec, strings, result, error, check, progress):
    name = spec.name
    width = len(spec.headers[-1])
    height = len(spec.headers) + len(spec.pixels)
    letters = [column(i) for i in range(1, width + 1)]
    dimension = f"A1:{letters[-1]}{height}"
    expected = iter(enumerate(spec.rows(), 1))
    current = next(expected, None)
    data = None
    sections = 0
    for event, node in ET.iterparse(source, events=("start", "end")):
        if event == "start":
            if node.tag == MAIN + "sheetData":
                sections += 1
                data = node
            elif node.tag == MAIN + "dimension" and node.get("ref") != dimension:
                error(name, "dimension", dimension, node.get("ref"))
            continue
        if node.tag == MAIN + "sheetData":
            data = None
        if node.tag != MAIN + "row":
            continue
        check()
        n = int(node.get("r", "0"))
        while current and current[0] < n:
            error(name, f"A{current[0]}", "row present", "<missing row>")
            current = next(expected, None)
        if data is None or not current or current[0] != n:
            error(name, f"A{n}", "no additional row", "unexpected row")
        else:
            compare_row(node, name, n, current[1], letters, strings, result, error)
            current = next(expected, None)
        node.clear()
        if data is not None:
            data.clear()
        progress(min(n, height), height)
    if sections != 1:
        error(name, "sheetData", 1, sections)
    while current:
        check()
        error(name, f"A{current[0]}", "row present", "<missing row>")
        current = next(expected, None)


def check_book(stream, sheets, result, error, check, progress):
    with ZipFile(stream) as archive:
        names = set(archive.namelist())
        if len(names) != len(archive.infolist()):
            error("-", "package", "unique XML entries", "duplicate entries")
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {}
        for link in rels:
            if link.get("Type", "").endswith("/worksheet"):
                key = link.get("Id")
                target = posixpath.normpath(posixpath.join("xl", link.get("Target", ""))).lstrip("/")
                if key in targets or target in targets.values() or link.get("TargetMode") == "External":
                    error("-", "relationships", "one local target per sheet", target)
                targets[key] = target
        actual = workbook.findall(MAIN + "sheets/" + MAIN + "sheet")
        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = [text_content(si) for si in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        linked = set()
        for i, (sheet, node) in enumerate(zip_longest(sheets, actual)):
            check()
            if node is None:
                error(sheet.name, "-", sheet.name, "<missing sheet>")
                continue
            title = node.get("name", "?")
            if sheet is None:
                error(title, "-", "no extra sheet", title)
                continue
            if title != sheet.name:
                error(title, "name", sheet.name, title)
            part = targets.get(node.get(RID))
            if part in linked or part not in names:
                error(title, "relationship", "unique worksheet", part)
                continue
            linked.add(part)
            with archive.open(part) as source:
                check_sheet(source, sheet, strings, result, error, check,
                            lambda n, total: progress((i + n / total) / len(sheets)))
        parts = {n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)}
        for extra in sorted((parts | set(targets.values())) - linked):
            error("-", "package", "no unreferenced sheet", extra)
