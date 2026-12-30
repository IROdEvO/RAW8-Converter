"""Generate CSV and XLSX from one verified acquisition without Excel automation."""

import csv
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from .localization import Message

HEADERS = (
    "Filename-->",
    "Mode/Unit-->",
    "Int.time[ms]-->",
    "NrOfAverages-->",
    "Smoothing-->",
    "Wavelength [nm]",
)

SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def excel_column(number: int) -> str:
    """Convert a 1-based column index to Excel's A, B, ..., AA notation."""
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def numeric_cell(address: str, value: float | int, style: str = "") -> str:
    # repr preserves the parsed floating-point value without three-decimal rounding.
    integer = int(value)
    number = str(integer) if value == integer else repr(value)
    return f'<c r="{address}"{style}><v>{number}</v></c>'


def text_cell(address: str, value: str, style: str = "") -> str:
    return f'<c r="{address}"{style} t="inlineStr"><is><t>{escape(value)}</t></is></c>'


def metadata(scans):
    for label, attr in zip(HEADERS[:5], ("filename", None, "integration_ms", "averages", "smoothing")):
        yield [label, *(getattr(scan, attr) if attr else None for scan in scans.values())]


def headers(data, plan, serial, analysis, excluded):
    if serial is not None:
        scans = data[serial]
        if analysis:
            head = [[HEADERS[-1], *(f"Scan_{n:04d}" for n in scans)]]
        else:
            head = [*metadata(scans), [HEADERS[-1], *([None] * len(scans))]]
        return head

    head = []
    if not analysis:
        head.append(["Overlap method", plan.label])
        for join, value in plan.cuts.items():
            head.append([plan.rule(join), "Cut [nm]", value])
        if excluded:
            head.append(["Excluded scan IDs", excluded])
        for name, scans in data.items():
            for label, *values in metadata(scans):
                head.append([label, name, *values])
    ids = next(iter(data.values()))
    head.append([HEADERS[-1], *([] if analysis else ["Channel"]), *(f"Scan_{n:04d}" for n in ids)])
    return head


def table(data, grids, plan, serial, analysis, excluded):
    """Return metadata/header rows and a lazy iterator of the numerical rows."""
    head = headers(data, plan, serial, analysis, excluded)
    if serial is not None:
        scans = data[serial]
        rows = ([wave, *(scan.intensities[i] for scan in scans.values())]
                for i, wave in enumerate(grids[serial]))
    else:
        rows = ([wave, *([] if analysis else [name]), *(scan.intensities[i] for scan in data[name].values())]
                for wave, name, i in plan.rows(grids))
    return head, rows


def write_csv(target, job, data, output, check, advance):
    head, rows = table(data, job.grids, job.plan, output.serial,
                       output.layout == "analysis", job.excluded)
    writer = csv.writer(target)
    writer.writerows(head)
    for row in rows:
        check()
        writer.writerow(row)
        advance(len(row) - (2 if output.serial is None and output.layout == "avasoft" else 1))


def verify_rows(path, expected, check):
    """Compare the exact UTF-8 CSV stream, including quoting, CRLF and EOF."""
    with path.open("rb") as source:
        class Compare:
            row = 0

            def write(self, text):
                self.row += 1
                encoded = text.encode("utf-8")
                if source.read(len(encoded)) != encoded:
                    raise ValueError(Message("verify.csv", row=self.row))

        sink = Compare()
        writer = csv.writer(sink)
        for values in expected:
            check()
            writer.writerow(values)
        if source.read(1):
            raise ValueError(Message("verify.csv", row=sink.row + 1))


def worksheet_prefix(last_address):
    return (
        XML_DECLARATION
        + f'<worksheet xmlns="{SPREADSHEET_NS}">'
        + f'<dimension ref="A1:{last_address}"/>'
        + '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        + '<sheetFormatPr defaultColWidth="18.625" defaultRowHeight="13.5"/>'
        + '<cols><col min="1" max="1" width="14.625" style="1" customWidth="1"/></cols>'
        + '<sheetData>'
    )


def write_worksheet(archive, index, job, data, serial, analysis, check, advance):
    head, rows = table(data, job.grids, job.plan, serial, analysis, job.excluded)
    height = len(head) + (len(job.grids[serial]) if serial else job.plan.size)
    width = max(map(len, head))
    if width > 16384 or height > 1048576:
        raise ValueError(Message("write.limit"))
    columns = [excel_column(i + 1) for i in range(width)]
    last_address = f"{columns[-1]}{height}"
    first_column_style = ' s="1"'

    with archive.open(f"xl/worksheets/sheet{index}.xml", "w") as target:
        def write(value: str) -> None:
            target.write(value.encode("utf-8"))

        write(worksheet_prefix(last_address))

        def emit(number, values, spectral):
            cells = []
            for col, value in zip(columns, values):
                if value is None:
                    continue
                style = first_column_style if col == "A" and (spectral or serial) else ""
                address = f"{col}{number}"
                if isinstance(value, str):
                    if len(value) > 32767:
                        raise ValueError(Message("write.metadata"))
                    cells.append(text_cell(address, value, style))
                else:
                    cells.append(numeric_cell(address, value, style))
            write(f'<row r="{number}">' + "".join(cells) + "</row>")

        for n, row in enumerate(head, 1):
            emit(n, row, False)
        for n, row in enumerate(rows, len(head) + 1):
            check()
            emit(n, row, True)
            advance(len(row) - (2 if serial is None and not analysis else 1))
        write('</sheetData></worksheet>')


def workbook_styles() -> str:
    return XML_DECLARATION + f"""
<styleSheet xmlns="{SPREADSHEET_NS}">
  <numFmts count="1"><numFmt numFmtId="164" formatCode="0.000"/></numFmts>
  <fonts count="1"><font><sz val="11"/><color rgb="FF000000"/><name val="Aptos Narrow"/><family val="2"/><charset val="134"/></font></fonts>
  <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="2">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def workbook_parts(names):
    """Non-worksheet XML in package order, parameterized by sheet identities."""
    sheets = []
    sheet_relationships = []
    sheet_content_types = []
    for index, serial in enumerate(names, start=1):
        sheet_name = f"{serial}_01" if serial else "Merged"
        if len(sheet_name) > 31:
            raise ValueError(Message("write.sheet", name=sheet_name))
        sheets.append(
            f'<sheet name={quoteattr(sheet_name)} sheetId="{index}" r:id="rId{index}"/>'
        )
        sheet_relationships.append(
            f'<Relationship Id="rId{index}" Type="{OFFICE_REL_NS}/worksheet" Target="worksheets/sheet{index}.xml"/>'
        )
        sheet_content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )

    return {
        "xl/workbook.xml": (
            XML_DECLARATION
            + f'<workbook xmlns="{SPREADSHEET_NS}" xmlns:r="{OFFICE_REL_NS}">'
            + f'<bookViews><workbookView activeTab="{len(sheets) - 1}"/></bookViews>'
            + '<sheets>' + "".join(sheets) + '</sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            XML_DECLARATION
            + f'<Relationships xmlns="{PACKAGE_REL_NS}">'
            + "".join(sheet_relationships)
            + f'<Relationship Id="rIdStyles" Type="{OFFICE_REL_NS}/styles" Target="styles.xml"/>'
            + "</Relationships>"
        ),
        "xl/styles.xml": workbook_styles(),
        "_rels/.rels": (
            XML_DECLARATION
            + f'<Relationships xmlns="{PACKAGE_REL_NS}">'
            + f'<Relationship Id="rId1" Type="{OFFICE_REL_NS}/officeDocument" Target="xl/workbook.xml"/>'
            + "</Relationships>"
        ),
        "[Content_Types].xml": (
            XML_DECLARATION
            + f'<Types xmlns="{CONTENT_NS}">'
            + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            + '<Default Extension="xml" ContentType="application/xml"/>'
            + '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            + "".join(sheet_content_types)
            + "</Types>"
        ),
    }


def write_workbook(target, job, data, output, check, advance):
    names = list(data) if job.plan.method == "separate" else [None]
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
        parts = workbook_parts(names)
        for index, serial in enumerate(names, start=1):
            write_worksheet(archive, index, job, data, serial, output.layout == "analysis", check, advance)
        for name, content in parts.items():
            archive.writestr(name, content)
