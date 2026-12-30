"""Session-only, read-only audit of the last completed conversion."""

import csv
import hashlib
import os
import shutil
import stat
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .audit_csv import check_csv
from .audit_progress import AuditProgress, saved_bytes
from .audit_source import expected_sheets, read_spectrum
from .audit_xlsx import check_book
from .jobs import Cancelled
from .localization import Message
from .reader import source_stamp

REPORT_HEADER = ("Result", "RAW8 files", "Workbooks", "CSV data files", "Conversion reports",
                 "Values", "Mismatches", "Unavailable")


@dataclass(frozen=True)
class AcquisitionReceipt:
    folder: Path
    sources: dict
    books: dict
    csvs: dict
    method: str
    exclude: bool
    manual: dict
    output_folder: Path
    inventory: frozenset | None
    formats: tuple
    layouts: tuple
    index: tuple | None = None


def _data_files(folder):
    return frozenset(p.name for p in folder.iterdir()
                     if p.suffix.casefold() in (".xlsx", ".csv") and not p.name.startswith("~$"))


def _digest(stream, check):
    fingerprint = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        check()
        fingerprint.update(block)
    return fingerprint.digest()


def receipt(batch, settings, check=lambda: None):
    """Copy paths, identities and user choices only. No Job, Plan, grid or Scan."""
    if not batch.succeeded or not batch.saved_files:
        return ()
    index = None
    if batch.index_path:
        # The optional conversion log is not a spectral table. Remember only
        # a fingerprint of the verified log, never its rows or any spectra.
        path = batch.index_path
        try:
            stamp = source_stamp(path)
            with _open(path, stamp) as stream:
                digest = _digest(stream, check)
            index = (path, stamp, digest)
        except (OSError, ValueError):
            index = (path, None, None)
    manual = {(pair.left, pair.right): value for pair, value in (settings.manual or {}).items()}
    records = []
    inventory = {}
    for job in batch.jobs:
        sources = {}
        for channel in job.run.files.values():
            for path in channel.values():
                # Intentionally excluded incomplete detections still belong to the inventory.
                try:
                    sources[path] = job.stamps.get(path) or source_stamp(path)
                except (ValueError, OSError):
                    sources[path] = None
        books = {out.path: (out.layout, batch.saved_files.get(out.path))
                 for out in job.outputs if out.kind == "xlsx"}
        csvs = {out.path: (out.layout, batch.saved_files.get(out.path), out.serial)
                for out in job.outputs if out.kind == "csv"}
        if books or csvs:
            parent = job.outputs[0].path.parent
            if parent not in inventory:
                try:
                    inventory[parent] = _data_files(parent)
                except OSError:
                    inventory[parent] = None
            records.append(AcquisitionReceipt(
                job.run.folder, sources, books, csvs, settings.method, settings.exclude,
                manual.copy(), parent, inventory[parent], tuple(settings.formats), tuple(settings.layouts), index))
            index = None  # One log per batch.
    return tuple(records)


class Result:
    def __init__(self):
        self.raw = self.books = self.csvs = self.reports = 0
        self.values = self.errors = self.unavailable = 0
        self.preview = []
        self.details = tempfile.SpooledTemporaryFile(max_size=1024*1024, mode="w+t",
                                                     encoding="utf-8", newline="")

    @property
    def status(self):
        if self.unavailable or not (self.books or self.csvs or self.errors):
            return "Could not verify"
        return "FAIL" if self.errors else "PASS"

    def issue(self, path, sheet, cell, expected, found, unavailable=False):
        if unavailable:
            self.unavailable += 1
        else:
            self.errors += 1
        row = ("Could not verify" if unavailable else "FAIL", str(path), sheet, cell,
               "<blank>" if expected is None else str(expected), str(found))
        if len(self.preview) < 100:
            self.preview.append(row)
        csv.writer(self.details).writerow(row)

    def export(self, path):
        # Never overwrite a source, workbook or earlier report.
        if path.suffix.lower() != ".csv":
            raise ValueError("Choose a .csv filename")
        with path.open("x", encoding="utf-8-sig", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(REPORT_HEADER)
            writer.writerow([self.status, self.raw, self.books, self.csvs, self.reports,
                             self.values, self.errors, self.unavailable])
            writer.writerow(["Status", "File", "Sheet", "Cell", "Expected", "Found"])
            self.details.seek(0)
            shutil.copyfileobj(self.details, target)


def _open_windows(path):
    import ctypes
    import msvcrt
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    handle = create(str(path), 0x80000000, 0, None, 3, 0x80, None)  # read, no sharing, existing
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(w.HANDLE(handle))
        raise
    return os.fdopen(fd, "rb")


@contextmanager
def _open(path, before):
    if path.resolve(strict=True) != path:
        raise OSError("Redirected path")
    if path.suffix.lower() in (".xlsx", ".csv"):
        for name in ("~$" + path.name, ".~lock." + path.name + "#"):
            if os.path.lexists(path.with_name(name)):
                raise OSError("Export lock file present")
    stream = _open_windows(path) if os.name == "nt" else path.open("rb")
    with stream:
        if os.name != "nt":
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or
                (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != before[:4]):
            raise OSError("File replaced while opening")
        yield stream
    if source_stamp(path) != before:
        raise OSError("File changed while reading")


def _coverage(spec, channels, result):
    """Independently account for each requested format, layout and detector."""
    expected = Counter()
    for kind in spec.formats:
        separate_csv = kind == "csv" and spec.method == "separate"
        for layout in spec.layouts:
            for serial in (channels if separate_csv else (None,)):
                expected[kind, layout, serial] += 1
    actual = Counter(("xlsx", layout, None) for layout, _ in spec.books.values())
    actual.update(("csv", layout, serial) for layout, _, serial in spec.csvs.values())
    for key in expected.keys() | actual.keys():
        if expected[key] != actual[key]:
            kind, layout, serial = key
            result.issue(spec.output_folder, serial or "-", "-", f"{expected[key]} {layout} {kind}",
                         f"{actual[key]} files")


def _inventory(spec, result, visited):
    try:
        actual = {p.name for p in spec.folder.iterdir() if p.suffix.casefold() == ".raw8"}
        expected = {p.name for p in spec.sources}
        for name in sorted(actual - expected):
            result.issue(spec.folder / name, "-", "-", "no additional RAW8", "extra file")
        if spec.output_folder not in visited:
            visited.add(spec.output_folder)
            if spec.inventory is None:
                result.issue(spec.output_folder, "-", "-", "export inventory", "unavailable", True)
            else:
                for name in sorted(_data_files(spec.output_folder) - spec.inventory):
                    path = spec.output_folder / name
                    # Saving the audit report beside the data must allow another audit.
                    if path.suffix.lower() == ".csv" and path.is_file() and not path.is_symlink():
                        header = (",".join(REPORT_HEADER) + "\r\n").encode("utf-8-sig")
                        with path.open("rb") as stream:
                            if stream.read(len(header)) == header:
                                continue
                    result.issue(path, "-", "-", "no additional data file", "extra file")
    except OSError as exc:
        result.issue(exc.filename or spec.folder, "-", "-", "readable directory", exc, True)


def _open_paths(records, check):
    """Linux flock is advisory. Also catch ordinary opens visible in procfs."""
    if not sys.platform.startswith("linux"):
        return set()
    paths = {str(p) for spec in records for group in (spec.sources, spec.books, spec.csvs) for p in group}
    paths.update(str(spec.index[0]) for spec in records if spec.index)
    busy = set()
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        check()
        try:
            for fd in (process / "fd").iterdir():
                try:
                    name = os.readlink(fd)
                    if name in paths:
                        busy.add(Path(name))
                except OSError:
                    continue
        except OSError:
            continue
    return busy


def recheck(records, check=lambda: None, progress=lambda message: None, clock=time.monotonic):
    result = Result()
    meter = AuditProgress(records, result, progress, clock)
    inspected = {}
    seen = set()

    def identity(path):
        if path in busy:
            raise OSError("File open elsewhere")
        stamp = source_stamp(path)
        if stamp[:2] in seen:
            raise ValueError("Duplicate file identity")
        seen.add(stamp[:2])
        return stamp

    try:
        busy = _open_paths(records, check)
        for position, spec in enumerate(records, 1):
            check()
            meter.begin(position, spec)
            channels, grids = {}, {}
            complete = True
            raw_before = result.raw
            for i, (path, baseline) in enumerate(spec.sources.items(), 1):
                check()
                try:
                    before = identity(path)
                    if before != baseline:
                        raise OSError("Source changed since conversion")
                    with _open(path, before) as stream:
                        read_spectrum(stream, path, grids, channels)
                    inspected[path] = before
                    result.raw += 1
                except Cancelled:
                    raise
                except Exception as exc:
                    complete = False
                    result.issue(path, "-", "-", "original readable RAW8", exc, True)
                meter.update(i / len(spec.sources), path=path)
            meter.finish(Message("audit.sources", current=result.raw - raw_before,
                                 total=len(spec.sources), path=spec.folder), measured=complete)
            if complete:
                _coverage(spec, channels, result)
            tables = {}
            outputs = [(p, layout, stamp, None) for p, (layout, stamp) in spec.books.items()]
            outputs.extend((p, *info) for p, info in spec.csvs.items())
            for path, layout, baseline, serial in outputs:
                check()
                workbook = path in spec.books
                kind = "workbook" if workbook else "CSV"
                meter.start("xlsx" if workbook else "csv", saved_bytes(baseline), path.name)
                errors, unavailable = result.errors, result.unavailable
                try:
                    before = identity(path)
                    if before != baseline:
                        result.issue(path, "-", "-", f"original {kind}",
                                     f"{kind} changed since conversion", True)
                    if complete:
                        if layout not in tables:
                            tables[layout] = list(expected_sheets(spec, layout, grids, channels))
                        sheets = tables[layout]
                        with _open(path, before) as stream:
                            if workbook:
                                check_book(stream, sheets, result,
                                           lambda *args: result.issue(path, *args), check,
                                           meter.update)
                                result.books += 1
                            else:
                                if spec.method == "separate":
                                    sheet, = (s for s in sheets if serial in s.columns)
                                else:
                                    sheet, = sheets
                                check_csv(stream, sheet, result,
                                          lambda *args: result.issue(path, *args), check,
                                          meter.update)
                                result.csvs += 1
                        inspected[path] = before
                except Cancelled:
                    raise
                except Exception as exc:
                    result.issue(path, "-", "-", f"readable original {kind}", exc, True)
                if not complete or result.unavailable > unavailable:
                    detail = Message("audit.unavailable", path=path)
                elif result.errors > errors:
                    detail = Message("audit.mismatches", path=path, count=result.errors - errors)
                else:
                    detail = Message("audit.checked", path=path)
                meter.finish(detail, measured=path in inspected)
            # Release the previous acquisition before allocating the next one.
            channels.clear()
            grids.clear()
            tables.clear()
            sheet = sheets = None
            if spec.index:
                path, baseline, digest = spec.index
                check()
                meter.start("report", 1, Message("audit.report", file=path.name))
                try:
                    before = identity(path)
                    with _open(path, before) as stream:
                        found = _digest(stream, check)
                    if before != baseline or found != digest:
                        raise OSError("Conversion report changed since conversion")
                    inspected[path] = before
                    result.reports += 1
                except (OSError, ValueError) as exc:
                    result.issue(path, "-", "-", "original conversion report", exc, True)
                meter.finish(Message("audit.checked" if path in inspected else "audit.unavailable", path=path))
        if not records:
            return result
        visited = set()
        final_count = len(records) + len(inspected)
        meter.final_checks()
        for i, spec in enumerate(records, 1):
            check()
            _inventory(spec, result, visited)
            meter.update(i / final_count)
        for i, (path, stamp) in enumerate(inspected.items(), len(records) + 1):
            check()
            try:
                if source_stamp(path) != stamp:
                    raise OSError("File changed during verification")
            except (OSError, ValueError) as exc:
                result.issue(path, "-", "-", "stable file", exc, True)
            meter.update(i / final_count)
        meter.finish()
        return result
    except BaseException:
        result.details.close()
        raise
