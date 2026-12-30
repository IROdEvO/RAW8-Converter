"""Read back staged exports against the reviewed plan and in-memory RAW8 scans.

Do not call the writer's table, header, pixel-order or cell serializers here.
Only the static workbook envelope and the format constants are shared.
"""

from itertools import chain
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile

from .localization import Message
from .writers import HEADERS, excel_column, verify_rows, workbook_parts, worksheet_prefix


def _expected_table(job, data, serial, analysis, check):
    """Derive the expected column order from reviewed IDs, never writer order."""
    separate = serial is not None
    detectors = (serial,) if separate else tuple(job.files)
    ids = tuple(sorted(job.files[serial])) if separate else job.ids
    sources = {}
    for detector in detectors:
        check()
        scans = data[detector]
        if scans.keys() != job.files[detector].keys() or len(scans) != len(ids):
            raise ValueError(Message("verify.source", serial=detector))
        ordered = []
        for n in ids:
            scan = scans.get(n)
            if (scan is None or scan.serial != detector
                    or scan.filename != job.files[detector][n].name
                    or scan.wavelengths != job.grids[detector]
                    or len(scan.intensities) != len(scan.wavelengths)):
                raise ValueError(Message("verify.source", serial=detector))
            ordered.append(scan)
        sources[detector] = ordered

    head = []
    if not analysis:
        if not separate:
            head.append(["Overlap method", job.plan.label])
            for join, value in job.plan.cuts.items():
                head.append([job.plan.rule(join), "Cut [nm]", value])
            if job.excluded:
                head.append(["Excluded scan IDs", job.excluded])
        for detector, scans in sources.items():
            prefix = [] if separate else [detector]
            head.extend([
                [HEADERS[0], *prefix, *(s.filename for s in scans)],
                [HEADERS[1], *prefix, *([None] * len(ids))],
                [HEADERS[2], *prefix, *(s.integration_ms for s in scans)],
                [HEADERS[3], *prefix, *(s.averages for s in scans)],
                [HEADERS[4], *prefix, *(s.smoothing for s in scans)],
            ])
    channel = not (separate or analysis)
    labels = ([None] * len(ids) if separate and not analysis
              else [f"Scan_{n:04d}" for n in ids])
    head.append([HEADERS[5], *(["Channel"] if channel else []), *labels])

    def rows():
        # Independent of Plan.rows(). Keep ties in wavelength, serial, pixel order.
        if separate:
            pixels = ((w, serial, i) for i, w in enumerate(sources[serial][0].wavelengths))
        else:
            pixels = sorted((sources[s][0].wavelengths[i], s, i)
                            for s in detectors for i in job.plan.pixels[s])
        for wave, detector, i in pixels:
            check()
            values = [scan.intensities[i] for scan in sources[detector]]
            yield [wave, detector, *values] if channel else [wave, *values]

    height = len(head) + (len(sources[serial][0].wavelengths) if separate else job.plan.size)
    return head, rows(), height, len(ids)


def verify_csv(path, job, data, output, check, advance):
    head, rows, _, scans = _expected_table(job, data, output.serial,
                                           output.layout == "analysis", check)

    def records():
        yield from head
        for row in rows:
            yield row
            advance(scans)

    verify_rows(path, records(), check)


def _row_bytes(columns, number, values, styled):
    """Canonical XML for one expected row, including addresses and blank positions."""
    cells = [f'<row r="{number}">']
    for column, value in zip(columns, values, strict=True):
        if value is None:
            continue
        style = ' s="1"' if styled and column == "A" else ""
        start = f'<c r="{column}{number}"{style}'
        if isinstance(value, str):
            cells.append(f'{start} t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        else:
            # XLSX stores whole values as integers. Never round a fractional sample.
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            cells.append(f'{start}><v>{value!r}</v></c>')
    cells.append('</row>')
    return "".join(cells).encode("utf-8")


def _verify_sheet(stream, job, data, serial, analysis, check, advance):
    head, rows, height, scans = _expected_table(job, data, serial, analysis, check)
    columns = [excel_column(i) for i in range(1, len(head[-1]) + 1)]
    prefix = worksheet_prefix(f"{columns[-1]}{height}").encode("utf-8")
    if stream.read(len(prefix)) != prefix:
        raise ValueError(Message("verify.workbook"))
    for n, values in enumerate(chain(head, rows), 1):
        spectral = n > len(head)
        if not spectral:
            check()
        expected = _row_bytes(columns[:len(values)], n, values, spectral or serial is not None)
        if stream.read(len(expected)) != expected:
            raise ValueError(Message("verify.sheet", sheet=f"{serial}_01" if serial else "Merged", row=n))
        if spectral:
            advance(scans)
    end = b"</sheetData></worksheet>"
    if stream.read(len(end) + 1) != end:
        raise ValueError(Message("verify.workbook"))


def verify_workbook(path, job, data, output, check, advance):
    """Bounded reads compare every uncompressed part, including ZIP CRC and EOF."""
    names = list(job.files) if job.plan.method == "separate" else [None]
    parts = workbook_parts(names)
    sheets = {f"xl/worksheets/sheet{i}.xml": s for i, s in enumerate(names, 1)}
    expected = set(parts) | set(sheets)
    try:
        with ZipFile(path) as package:
            if len(package.infolist()) != len(expected) or set(package.namelist()) != expected:
                raise ValueError(Message("verify.workbook"))
            for name, xml in parts.items():
                check()
                content = xml.encode("utf-8")
                with package.open(name) as stream:
                    if stream.read(len(content) + 1) != content:
                        raise ValueError(Message("verify.workbook"))
            for name, serial in sheets.items():
                check()
                with package.open(name) as stream:
                    _verify_sheet(stream, job, data, serial, output.layout == "analysis",
                                  check, advance)
    except BadZipFile as exc:
        raise ValueError(Message("verify.workbook")) from exc
