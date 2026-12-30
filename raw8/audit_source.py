"""Independent AVS84 reader and worksheet specification for saved-file audits."""

import math
import re
import struct
from array import array
from dataclasses import dataclass
from itertools import groupby, pairwise
from sys import byteorder


@dataclass
class Spectrum:
    name: str
    integration: float
    averages: int
    smoothing: int
    values: array


def read_spectrum(stream, path, grids, channels):
    match = re.fullmatch(r"([A-Za-z0-9]+)_([0-9]+)\.raw8", path.name, re.I | re.ASCII)
    if not match:
        raise ValueError("Invalid RAW8 filename")
    serial, number = match[1], int(match[2])
    header = stream.read(328)
    if len(header) != 328 or header[:6] != b"AVS84\x01" or header[11]:
        raise ValueError("Expected single-spectrum AVS84 Scope data")
    if header[14:24].split(b"\0")[0].decode("ascii") != serial:
        raise ValueError("Detector serial disagrees with filename")
    # Derive array lengths from the actual file size before trusting pixel bounds.
    size = stream.seek(0, 2)
    trailer = {0: 0, 13: 3789}.get((size - 328) % 16)
    if trailer is None or int.from_bytes(header[6:10], "little") + 16 != size:
        raise ValueError("Unsupported AVS84 length")
    count = (size - 328 - trailer) // 16
    first, last, integration = struct.unpack_from("<HHf", header, 89)
    if count <= 0 or count != last - first + 1:
        raise ValueError("Invalid pixel bounds")
    if not math.isfinite(integration) or integration <= 0:
        raise ValueError("Invalid integration time")
    averages = int.from_bytes(header[101:105], "little")
    smoothing = int.from_bytes(header[107:109], "little")
    stream.seek(328)
    grid = struct.unpack(f"<{count}f", stream.read(count * 4))
    if serial not in grids:
        if not all(map(math.isfinite, grid)) or any(a >= b for a, b in pairwise(grid)):
            raise ValueError("Invalid calibration")
        grids[serial] = grid
    elif grids[serial] != grid:
        raise ValueError("Inconsistent detector calibration")
    values = array("f")
    values.frombytes(stream.read(count * 4))
    if byteorder != "little":
        values.byteswap()
    if len(values) != count or not all(map(math.isfinite, values)):
        raise ValueError("Missing or non-finite Scope intensity")
    scans = channels.setdefault(serial, {})
    if number in scans:
        raise ValueError("Duplicate scan for detector")
    scans[number] = Spectrum(path.name, integration, averages, smoothing, values)


def compact(numbers):
    labels = []
    for _, group in groupby(enumerate(sorted(numbers)), lambda pair: pair[1] - pair[0]):
        ids = [n for _, n in group]
        labels.append(str(ids[0]) if len(ids) == 1 else f"{ids[0]}-{ids[-1]}")
    return ", ".join(labels)


METHODS = {"next": "Prefer next channel", "auto": "Split at midpoint",
           "previous": "Prefer previous channel", "keep": "Keep all", "manual": "Manual"}


def crossovers(spec, grids):
    """Apply inequalities directly to each sample. No converter pixel ranges."""
    order = sorted(grids, key=lambda s: (grids[s][0], s))
    keep = {s: [True] * len(grids[s]) for s in order}
    rules = []
    if spec.method != "keep":
        for index, (left, right) in enumerate(pairwise(order)):
            a, b = grids[left], grids[right]
            lo, hi = b[0], a[-1]
            if lo > hi:
                continue
            if (lo == a[0] or b[-1] <= hi or
                    (index + 2 < len(order) and grids[order[index + 2]][0] <= hi)):
                raise ValueError("Ambiguous channel overlap")
            choice = spec.manual.get((left, right)) if spec.method == "manual" else spec.method
            cut = {"next": lo, "previous": hi, "auto": (lo + hi) / 2}.get(choice, choice)
            if not isinstance(cut, (float, int)) or not lo <= cut <= hi:
                raise ValueError("Missing or invalid manual crossover")
            incoming = choice == "next"
            rule = (f"{left} < cut, {right} >= cut" if incoming else
                    f"{left} <= cut, {right} > cut")
            rules.append([rule, "Cut [nm]", cut])
            for i, wave in enumerate(a):
                if wave > cut or (wave == cut and incoming):
                    keep[left][i] = False
            for i, wave in enumerate(b):
                if wave < cut or (wave == cut and not incoming):
                    keep[right][i] = False
    if any(not any(flags) for flags in keep.values()):
        raise ValueError("Crossover removes an entire detector")
    pixels = sorted((w, s, i) for s in order for i, w in enumerate(grids[s]) if keep[s][i])
    return rules, pixels


def metadata(scans, detector=None):
    prefix = [] if detector is None else [detector]
    for label, attr in (("Filename-->", "name"), ("Mode/Unit-->", None),
                        ("Int.time[ms]-->", "integration"), ("NrOfAverages-->", "averages"),
                        ("Smoothing-->", "smoothing")):
        yield [label, *prefix, *(getattr(scan, attr) if attr else None for scan in scans)]


@dataclass
class Sheet:
    name: str
    headers: list
    pixels: list
    columns: dict
    channel: bool = False

    def rows(self):
        yield from self.headers
        for wave, serial, index in self.pixels:
            row = [wave, serial] if self.channel else [wave]
            row.extend(scan.values[index] for scan in self.columns[serial])
            yield row


def expected_sheets(spec, layout, grids, channels):
    if not channels or layout not in ("avasoft", "analysis"):
        raise ValueError("Missing sources or unsupported layout")
    ava = layout == "avasoft"
    if spec.method == "separate":
        for serial in sorted(channels):
            ids = sorted(channels[serial])
            scans = [channels[serial][n] for n in ids]
            head = list(metadata(scans)) if ava else []
            head.append(["Wavelength [nm]", *(None if ava else f"Scan_{n:04d}" for n in ids)])
            pixels = [(wave, serial, i) for i, wave in enumerate(grids[serial])]
            yield Sheet(serial + "_01", head, pixels, {serial: scans})
        return

    sets = [set(scans) for scans in channels.values()]
    common = set.intersection(*sets)
    excluded = set.union(*sets) - common
    if not common or (excluded and not spec.exclude):
        raise ValueError("Incomplete channel set")
    ids = sorted(common)
    columns = {s: [channels[s][n] for n in ids] for s in sorted(channels)}
    rules, pixels = crossovers(spec, grids)
    head = []
    if ava:
        head.append(["Overlap method", METHODS[spec.method]])
        head.extend(rules)
        if excluded:
            head.append(["Excluded scan IDs", compact(excluded)])
        for s, scans in columns.items():
            head.extend(metadata(scans, s))
    head.append(["Wavelength [nm]", *(["Channel"] if ava else []), *(f"Scan_{n:04d}" for n in ids)])
    yield Sheet("Merged", head, pixels, columns, ava)
