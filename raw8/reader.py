"""Discovery and strict single-spectrum AVS84 scope-mode reader."""

from __future__ import annotations

import os
import re
import stat
import sys
from array import array
from dataclasses import dataclass
from itertools import pairwise
from math import isfinite
from pathlib import Path
from struct import pack, unpack_from

from .localization import Message, diagnostic

# AvaSoft 8.4+ AVS84 offsets verified against a reference AvaSoft export.
SPECTRUM_OFFSET = 328
# Four float32 arrays. The local AVS84 Scope recordings include a fixed
# trailer. Compact fixtures end at the reference array. Never infer a
# variable trailer from an untrusted pixel count.
ARRAY_BYTES_PER_PIXEL = 16
SCOPE_TRAILER_BYTES = (0, 3789)
WINDOWS = os.name == "nt"
FILENAME_PATTERN = re.compile(r"([A-Za-z0-9]+)_(\d+)\.raw8", re.IGNORECASE | re.ASCII)


@dataclass
class Scan:
    filename: str
    serial: str
    integration_ms: float
    averages: int
    smoothing: int
    wavelengths: tuple[float, ...]
    intensities: array


@dataclass
class Acquisition:
    folder: Path
    files: dict[str, dict[int, Path]]
    grids: dict[str, tuple[float, ...]]
    ids: tuple[int, ...]
    incomplete: frozenset[int]
    error: str = ""

    @property
    def count(self):
        return sum(map(len, self.files.values()))


def redirected(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def directory(path: Path) -> Path:
    path = path.absolute()
    if redirected(path.lstat()) or not path.is_dir() or path.resolve(strict=True) != path:
        raise ValueError(Message("read.direct", path=path))
    return path


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            getattr(info, "st_birthtime_ns", None), info.st_ctime_ns)


def source_stamp(path):
    info = path.lstat()
    if redirected(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(Message("read.invalid", path=path))
    return identity(info)


def read_raw8(path: Path, folder: Path, reviewed=None, calibration=None) -> Scan:
    match = FILENAME_PATTERN.fullmatch(path.name)
    if match is None or path.parent != folder or path.resolve(strict=True) != path:
        raise ValueError(Message("read.invalid", path=path))

    before = source_stamp(path)
    if reviewed is not None and before != reviewed:
        raise ValueError(Message("read.changed", file=path.name))

    def direct_open(name, flags):
        return os.open(name, flags | getattr(os, "O_NOFOLLOW", 0))

    with open(path, "rb", opener=direct_open) as source:
        opened = os.fstat(source.fileno())
        handle_stamp = identity(opened)
        # On Windows, lstat can report creation time in ctime while fstat
        # reports metadata change time. Compare ctime only within each API.
        same_file = handle_stamp[:-1] == before[:-1] if WINDOWS else handle_stamp == before
        if not same_file:
            raise ValueError(Message("read.unstable", file=path.name))
        header = source.read(SPECTRUM_OFFSET)
        if len(header) != SPECTRUM_OFFSET or header[:6] != b"AVS84\x01":
            raise ValueError(Message("read.header", file=path.name))
        if unpack_from("<I", header, 6)[0] + 16 != opened.st_size:
            raise ValueError(Message("read.length", file=path.name))
        if header[11] != 0:
            raise ValueError(Message("read.scope", file=path.name))

        serial = header[14:24].split(b"\x00", 1)[0].decode("ascii")
        if serial != match[1]:
            raise ValueError(Message("read.serial", file=path.name))
        first_pixel, last_pixel = unpack_from("<HH", header, 89)
        pixel_count = last_pixel - first_pixel + 1
        if pixel_count <= 0:
            raise ValueError(Message("read.pixel", file=path.name))
        payload = opened.st_size - SPECTRUM_OFFSET
        # These trailer lengths have different residues modulo 16, so
        # the file length determines at most one supported pixel count.
        trailer = payload - ARRAY_BYTES_PER_PIXEL * pixel_count
        if trailer not in SCOPE_TRAILER_BYTES:
            raise ValueError(Message("read.layout", file=path.name, count=pixel_count,
                                     size=opened.st_size))

        # Two uint16 bounds limit each array to 65,536 float32 values. Validate
        # space for all four arrays, but only read wavelength and native scope.
        wave_bytes = source.read(4 * pixel_count)
        scope = source.read(4 * pixel_count)
        if (len(wave_bytes) != 4 * pixel_count or len(scope) != 4 * pixel_count
                or identity(os.fstat(source.fileno())) != handle_stamp
                or source_stamp(path) != before):
            raise ValueError(Message("read.unstable", file=path.name))

    integration_ms = unpack_from("<f", header, 93)[0]
    averages = unpack_from("<I", header, 101)[0]
    smoothing = unpack_from("<H", header, 107)[0]
    if calibration is not None and calibration[0] == wave_bytes:
        # This exact representation was already validated during discovery.
        wavelengths = calibration[1]
    else:
        wavelengths = unpack_from(f"<{pixel_count}f", wave_bytes)
        if not all(map(isfinite, wavelengths)) or not all(a < b for a, b in pairwise(wavelengths)):
            raise ValueError(Message("read.values", file=path.name))
    intensities = array("f")
    intensities.frombytes(scope)
    if sys.byteorder != "little":
        intensities.byteswap()
    if not isfinite(integration_ms) or integration_ms <= 0 or not all(map(isfinite, intensities)):
        raise ValueError(Message("read.values", file=path.name))

    return Scan(path.name, serial, integration_ms, averages, smoothing, wavelengths, intensities)


def input_scope(folders):
    """Return a path anchor for output names and distinct roots for discovery."""
    roots = tuple(sorted(set(folders), key=lambda p: (str(p).casefold(), str(p))))
    if not roots:
        raise ValueError(Message("read.select"))
    if len(roots) == 1:
        return roots[0], roots
    parent = roots[0].parent
    if any(p.parent != parent or p == parent or p.name == ".." for p in roots):
        raise ValueError(Message("read.siblings"))
    return parent, roots


def discover_selected(folders, check=lambda: None, progress=lambda text: None):
    """Discover only the selected subtrees. The shared parent is not a search root."""
    _, roots = input_scope(folders)
    grid_pool = {}
    runs, warnings = [], []
    for root in roots:
        check()
        found, issues = discover(root, check, progress, grid_pool)
        runs.extend(found)
        warnings.extend(issues)
        if len(roots) > 1 and not found and not issues:
            warnings.append(Message("read.empty", path=root))
    return runs, warnings


def discover(root: Path, check=lambda: None, progress=lambda text: None, grid_pool=None):
    """Index filenames, reading just one representative spectrum per detector."""
    if grid_pool is None:
        grid_pool = {}
    pending = [directory(root)]
    runs, warnings = [], []
    while pending:
        check()
        folder = pending.pop()
        groups = {}
        issues = []
        progress(Message("read.index", path=folder))
        try:
            directory(folder)
            with os.scandir(folder) as entries:
                for entry in entries:
                    check()
                    path = folder / entry.name
                    raw = path.suffix.lower() == ".raw8"
                    try:
                        if redirected(entry.stat(follow_symlinks=False)):
                            (issues if raw else warnings).append(Message("read.redirect", path=path))
                        elif entry.is_dir(follow_symlinks=False):
                            pending.append(path)
                        elif raw:
                            match = FILENAME_PATTERN.fullmatch(entry.name)
                            if not match or not entry.is_file(follow_symlinks=False):
                                issues.append(Message("read.name", file=entry.name))
                                continue
                            serial, number = match[1], int(match[2])
                            channel = groups.setdefault(serial, {})
                            if number in channel:
                                issues.append(Message("read.duplicate", number=number, serial=serial))
                            else:
                                channel[number] = path
                    except OSError as exc:
                        issues.append(diagnostic(exc))
        except (OSError, ValueError) as exc:
            warnings.append(Message("read.issue", name=folder, issue=diagnostic(exc)))
            continue
        if not groups and not issues:
            continue
        groups = {s: dict(sorted(files.items())) for s, files in sorted(groups.items())}
        grids = {}
        for serial, files in groups.items():
            check()
            try:
                grid = read_raw8(files[min(files)], folder).wavelengths
                grids[serial] = grid_pool.setdefault(pack(f"<{len(grid)}f", *grid), grid)
            except (OSError, ValueError) as exc:
                issues.append(Message("read.issue", name=serial, issue=diagnostic(exc)))
        ids = set().union(*groups.values())
        complete = ids.copy()
        for files in groups.values():
            complete.intersection_update(files)
        if len({s.casefold() for s in groups}) != len(groups):
            issues.append(Message("read.case"))
        error = issues[0] if issues else ""
        if len(issues) > 1:
            error = Message("read.others", issue=error, count=len(issues) - 1)
        runs.append(Acquisition(folder, groups, grids, tuple(sorted(ids)),
                                frozenset(ids - complete), error))
    return sorted(runs, key=lambda a: str(a.folder).casefold()), warnings
