"""Plan and export complete acquisition folders."""

from __future__ import annotations

import csv
import errno
import os
import tempfile
from contextlib import contextmanager
from dataclasses import KW_ONLY, dataclass, field
from datetime import datetime
from pathlib import Path
from struct import pack

from .destination import (LAYOUTS, Output, check_output_length, export_root,
                          output_directory, output_paths, related_paths)
from .localization import Joined, Message, diagnostic, display, tr
from .merger import Join, ManualCut, Plan, plan_pixels
from .progress import ActiveClock, Progress
from .reader import Acquisition, directory, read_raw8, source_stamp
from .resources import CapacityError, MIB, check_memory, check_space, output_bytes
from .verification import verify_csv, verify_workbook
from .writers import verify_rows, write_csv, write_workbook


class Cancelled(Exception):
    pass


class OutputConflict(ValueError):
    """An existing data file prevents a consistent export."""


def span(lo, hi):
    return str(lo) if lo == hi else f"{lo}-{hi}"


def compact(ids):
    result = []
    first = last = None
    for n in sorted(ids):
        if last is None or n != last + 1:
            if first is not None:
                result.append(span(first, last))
            first = n
        last = n
    if first is not None:
        result.append(span(first, last))
    return ", ".join(result)


@dataclass(slots=True)
class Settings:
    destination: Path
    formats: tuple[str, ...]
    method: str = "separate"
    _: KW_ONLY
    exclude: bool = False
    manual: dict[Join, ManualCut] | None = None
    manual_grids: dict | None = None
    layouts: tuple[str, ...] = ("avasoft",)
    source_root: Path | None = None
    organization: str = "mirror"
    keep_folder: bool = False
    index: bool = False
    naming: str = "standard"


@dataclass
class Job:
    run: Acquisition
    files: dict
    grids: dict
    plan: Plan
    outputs: list[Output]
    notes: list[str]
    excluded: str
    ids: tuple[int, ...]
    relative_name: str
    stamps: dict = field(default_factory=dict)
    related: tuple[Path, ...] = ()


def acquisition_files(run, settings):
    """Include every detector and scan, subject to the incomplete-merge policy."""
    notes = []
    # Reuse the sorted discovery mappings without modifying the acquisition.
    files = {s: paths if list(paths) == sorted(paths) else dict(sorted(paths.items()))
             for s, paths in run.files.items()}
    ids = set().union(*files.values())
    complete = ids.copy()
    for paths in files.values():
        complete.intersection_update(paths)
    gaps = ids - complete
    excluded = ""
    if gaps:
        if settings.method == "separate":
            notes.append(Message("ids.incomplete", ids=compact(gaps)))
        elif not settings.exclude:
            raise ValueError(Message("ids.channels", ids=compact(gaps)))
        else:
            excluded = compact(gaps)
            notes.append(Message("ids.excluded", ids=excluded))
            ids = complete
            files = {s: {n: p for n, p in paths.items() if n in ids} for s, paths in files.items()}
    return {s: paths for s, paths in files.items() if paths}, tuple(sorted(ids)), notes, excluded


def make_job(run, settings):
    if run.error:
        raise ValueError(run.error)
    files, ids, notes, excluded = acquisition_files(run, settings)
    if not ids:
        return None, Message("ids.none", notes=Joined(notes, " "))
    grids = {s: run.grids[s] for s in files}
    if settings.method == "manual" and grids != settings.manual_grids:
        raise ValueError(Message("job.manual"))
    plan = plan_pixels(grids, settings.method, settings.manual)
    separate = plan.method == "separate"
    outputs = list(output_paths(run.folder, files, settings))
    if "xlsx" in settings.formats:
        metadata = "avasoft" in settings.layouts
        width = max(map(len, files.values())) + (2 if metadata and not separate else 1)
        height = (max(map(len, grids.values())) if separate else plan.size) + 1
        if metadata:
            height += 5 if separate else 1 + len(plan.cuts) + 5 * len(files) + bool(excluded)
        if width > 16384 or height > 1048576:
            raise ValueError(Message("job.excel"))
    relative = run.folder.relative_to(settings.source_root or run.folder)
    job = Job(run, files, grids, plan, outputs, notes + plan.notes, excluded, ids,
              str(relative) if relative.parts else run.folder.name,
              related=tuple(related_paths(run.folder, files, settings)))
    return job, ""


@dataclass
class Batch:
    destination: Path
    jobs: list[Job]
    skips: list[tuple[Job, Output]]
    index_path: Path | None
    unmatched: list[tuple[Path, str]]
    directories: dict = field(default_factory=dict)
    # Recheck receipts contain file identities only, never converted values.
    saved_files: dict = field(default_factory=dict, init=False)
    succeeded: bool = field(default=False, init=False)


def detector_differences(runs):
    """Serials seen in other selected acquisitions but absent from this one."""
    valid = [run for run in runs if not run.error and run.files]
    serials = {serial for run in valid for serial in run.files}
    return {run.folder: tuple(sorted(serials.difference(run.files)))
            for run in valid if len(run.files) != len(serials)}


def require_empty_outputs(jobs, check, saved=()):
    """Check requested files and their siblings before writing any data."""
    for job in jobs:
        for path in job.related:
            check()
            if path not in saved and os.path.lexists(path):
                raise OutputConflict(Message("job.conflict", path=path))


def prepare(runs, settings, check=lambda: None, progress=lambda message: None):
    destination = directory(settings.destination)
    if settings.index and not os.access(destination, os.W_OK):
        raise ValueError(Message("job.index", path=destination))
    jobs, skips, unmatched, lines, errors = [], [], [], [], []
    directories, volumes, inspected = {}, {}, set()
    index_path = None
    if settings.index:
        report_root = export_root(settings)
        report_ancestor = output_directory(settings.destination, report_root, reviewed=directories)
        index_path = report_root / "conversion_index.csv"
        if os.path.lexists(index_path):
            index_path = report_root / f"conversion_index_{datetime.now():%Y%m%d_%H%M%S_%f}.csv"
        check_output_length(index_path)
    seen = {str(index_path).casefold()} if index_path else set()
    parents = set()

    def reserve(folder, size):
        device = folder.stat().st_dev
        previous = volumes.get(device, (folder, 0))[1]
        volumes[device] = folder, size + previous

    def inspect(folder):
        if folder in inspected:
            return
        inspected.add(folder)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    check()
                    if entry.name.startswith(".raw8-") and entry.name.endswith(".tmp"):
                        lines.append(tr("job.temporary", path=entry.path))
        except OSError:
            # A writable drop folder may forbid listing other files.
            pass

    differences = detector_differences(runs)
    for position, run in enumerate(runs, 1):
        check()
        progress(Message("job.prepare", current=position, total=len(runs)))
        lines.append(str(run.folder))
        difference = None
        if run.folder in differences:
            difference = Message("job.detectors", found=", ".join(sorted(run.files)),
                                 absent=", ".join(differences[run.folder]))
            lines.append("  " + display(difference))
        try:
            job, reason = make_job(run, settings)
            if job is not None:
                parent = job.outputs[0].path.parent
                ancestor = output_directory(settings.destination, parent, reviewed=directories)
                if ancestor == parent:
                    inspect(parent)
                parents.update(str(p).casefold() for p in (parent, *parent.parents))
        except (ValueError, OSError) as exc:
            detail = f"{run.folder} — {display(exc)}"
            if difference:
                detail += "\n  " + display(difference)
            errors.append(detail)
            continue
        if job is None:
            unmatched.append((run.folder, reason))
            lines.append("  " + tr("job.skipped", reason=reason) + "\n")
            continue
        lines.append("  " + tr("job.data", scans=len(job.ids), channels=len(job.files),
                                 method=tr("method." + job.plan.method)))
        lines.append("  " + tr("job.ids", ids=compact(job.ids)))
        lines.extend("  " + display(note) for note in job.notes)
        if difference:
            job.notes.append(difference)
        for join, cut in job.plan.cuts.items():
            # Use the numeric value in the translated comparison, preserving boundary inclusion.
            rule = job.plan.rule(join).replace(" cut", f" {cut!r}")
            lines.append("  " + tr("job.cut", cut=cut, rule=rule))
        for serial, indices in job.plan.pixels.items():
            grid = job.grids[serial]
            lines.append("  " + tr("job.points", serial=serial, scans=len(job.files[serial]),
                                    kept=len(indices), removed=len(grid)-len(indices),
                                    first=grid[indices.start], last=grid[indices.stop-1]))
        pending = []
        for output in job.outputs:
            key = str(output.path).casefold()
            if key in seen:
                errors.append(tr("job.duplicate", path=output.path))
            seen.add(key)
            exists = os.path.lexists(output.path)
            if exists and output.path.is_dir():
                errors.append(tr("job.occupied", path=output.path))
            action = tr("job.skip" if exists else "job.write")
            layout = tr("layout." + output.layout)
            lines.append(f"  {action} · {layout}   {output.path}")
            if exists:
                skips.append((job, output))
            else:
                pending.append(output)
        job.outputs = pending
        if pending:
            reserve(ancestor, sum(output_bytes(job, out) for out in pending))
            try:
                directory(job.run.folder)
                for channel in job.files.values():
                    for path in channel.values():
                        check()
                        job.stamps[path] = source_stamp(path)
            except (ValueError, OSError) as exc:
                errors.append(f"{run.folder} — {display(exc)}")
                continue
            jobs.append(job)
        lines.append("")
    if seen & parents:
        errors.append(tr("job.collision"))
    if errors:
        raise ValueError("\n".join(errors))
    if jobs and skips:
        raise OutputConflict(Message("job.conflict", path=skips[0][1].path))
    require_empty_outputs(jobs, check)
    ready = sum(len(j.outputs) for j in jobs)
    summary = tr("job.summary", new=ready, skips=len(skips), empty=len(unmatched))
    if differences:
        summary = tr("job.detectorWarning", count=len(differences)) + "\n\n" + summary
    if skips:
        summary += "\n" + tr("job.unverified")
    if index_path and jobs:
        if report_ancestor == index_path.parent:
            inspect(report_ancestor)
        reserve(report_ancestor, 4096 * (1 + ready + len(skips) + len(unmatched)))
        summary += "\n" + tr("job.report", path=index_path)
    for folder, size in volumes.values():
        check()
        required, available = check_space(folder, size)
        summary += "\n" + tr("capacity.review", path=folder, need=required / MIB, free=available / MIB)
    batch = Batch(settings.destination, jobs, skips, index_path, unmatched, directories)
    return batch, summary + "\n\n" + "\n".join(lines)


@contextmanager
def staged(batch, path, binary, check, estimate):
    """Check the reviewed destination again before creation, verification and publication."""
    check()
    root = batch.destination
    parent = output_directory(root, path.parent, create=True, reviewed=batch.directories)
    check_space(parent, estimate)
    options = {} if binary else {"encoding": "utf-8", "newline": ""}
    temp = tempfile.NamedTemporaryFile(mode="w+b" if binary else "w", dir=parent,
                                       prefix=".raw8-", suffix=".tmp", delete=False, **options)
    staging = Path(temp.name)
    renamed = False
    created = None

    def validate_temp():
        output_directory(root, path.parent, reviewed=batch.directories)
        stamp = source_stamp(staging)
        if stamp[:2] != created:
            raise ValueError(Message("name.changed", path=staging))
        return stamp

    def finish_write():
        nonlocal written
        temp.close()
        check()
        written = validate_temp()
        if not written[2]:
            raise ValueError(Message("job.empty"))
        return staging

    written = None
    try:
        with temp:
            info = os.fstat(temp.fileno())
            created = info.st_dev, info.st_ino
            yield temp, finish_write
        check()
        if written is None or validate_temp() != written:
            raise ValueError(Message("name.changed", path=staging))
        if os.name == "nt":
            os.rename(staging, path)
            renamed = True
        else:
            os.link(staging, path)
    finally:
        if not renamed and created is not None:
            try:
                validate_temp()
            except (ValueError, OSError):
                # Never clean up a replacement file or follow a redirected parent.
                pass
            else:
                staging.unlink(missing_ok=True)


def publish(batch, job, data, output, check, meter, saved=()):
    workbook = output.kind == "xlsx"
    estimate = output_bytes(job, output)
    with staged(batch, output.path, workbook, check, estimate) as (temp, finish_write):
        writer = write_workbook if workbook else write_csv
        writer(temp, job, data, output, check, meter.advance)
        staging = finish_write()
        meter.verifying(output)
        verifier = verify_workbook if workbook else verify_csv
        verifier(staging, job, data, output, check, meter.advance)
        require_empty_outputs((job,), check, saved)


def load_data(job, check, meter):
    check_memory(job)
    data = {}
    for serial, paths in job.files.items():
        grid = job.grids[serial]
        calibration = pack(f"<{len(grid)}f", *grid), grid
        data[serial] = {}
        for i, (n, path) in enumerate(paths.items(), 1):
            check()
            scan = read_raw8(path, job.run.folder, job.stamps[path], calibration)
            if scan.serial != serial or scan.wavelengths != job.grids[serial]:
                raise ValueError(Message("job.calibration", file=path.name))
            scan.wavelengths = job.grids[serial]
            data[serial][n] = scan
            meter.advance(1, Message("progress.read", serial=serial, current=i, total=len(paths)))
    return data


def index_rows(batch, outcomes):
    yield ["Source directory", "Output path", "Format", "Layout", "Scans",
           "Spectral rows", "Detectors", "Method", "Cuts [nm]", "Status", "Notes"]
    for path, reason in batch.unmatched:
        yield [str(path), "", "", "", 0, 0, "", "", "", "Skipped", reason]
    for job, output, status, error in outcomes:
        serial = output.serial
        cuts = " | ".join(f"{job.plan.rule(j)}: {v!r}" for j, v in job.plan.cuts.items())
        yield [str(job.run.folder), str(output.path), output.kind, LAYOUTS[output.layout],
               len(job.files[serial]) if serial else len(job.ids),
               len(job.grids[serial]) if serial else job.plan.size,
               serial or ", ".join(job.files), job.plan.label, cuts, status,
               " | ".join(job.notes + ([error] if error else []))]


def write_index(batch, outcomes, check):
    estimate = 4096 * (1 + len(outcomes) + len(batch.unmatched))
    with staged(batch, batch.index_path, False, check, estimate) as (target, finish_write):
        writer = csv.writer(target)
        for row in index_rows(batch, outcomes):
            check()
            writer.writerow(row)
        verify_rows(finish_write(), index_rows(batch, outcomes), check)


def convert(batch, check, progress, clock=None):
    batch.succeeded = False
    batch.saved_files.clear()
    meter = Progress(batch, progress, clock or ActiveClock())
    outcomes = [(job, out, "Skipped", "Existing file") for job, out in batch.skips]
    skipped = Message("result.Skipped")
    report = [Message("result.file", status=skipped, path=out.path) for _, out in batch.skips]
    report.extend(Message("result.detail", status=skipped, path=folder, reason=reason)
                  for folder, reason in batch.unmatched)
    cancelled = False

    def record(job, output, status, error=""):
        outcomes.append((job, output, status, error))
        action = Message("result." + status)
        line = (Message("result.detail", status=action, path=output.path, reason=error) if error
                else Message("result.file", status=action, path=output.path))
        report.append(line)
        meter.advance(0, detail=line)

    try:
        # The review dialog can remain open while a different run finishes.
        require_empty_outputs(batch.jobs, check)
        for i, job in enumerate(batch.jobs, 1):
            check()
            meter.begin(i, job)
            try:
                data = load_data(job, check, meter)
            except (ValueError, OSError) as exc:
                meter.failed += len(job.outputs)
                for output in job.outputs:
                    record(job, output, "Failed", diagnostic(exc))
                meter.finish_folder()
                continue
            require_empty_outputs((job,), check)
            saved = set()
            for output in job.outputs:
                check()
                meter.writing(output)
                try:
                    publish(batch, job, data, output, check, meter, saved)
                except FileExistsError:
                    meter.finish_output(False)
                    meter.failed += 1
                    record(job, output, "Failed", Message("job.existing"))
                    raise OutputConflict(Message("job.conflict", path=output.path))
                except (Cancelled, OutputConflict):
                    raise
                except Exception as exc:
                    meter.finish_output(False)
                    meter.failed += 1
                    record(job, output, "Failed", diagnostic(exc))
                    if isinstance(exc, CapacityError) or (
                        isinstance(exc, OSError) and (exc.errno == errno.ENOSPC
                                                     or getattr(exc, "winerror", None) in (39, 112))
                    ):
                        raise CapacityError(Message("capacity.stop")) from exc
                else:
                    saved.add(output.path)
                    try:
                        batch.saved_files[output.path] = source_stamp(output.path)
                    except (ValueError, OSError):
                        # A receipt failure must not change the conversion outcome.
                        batch.saved_files[output.path] = None
                    meter.finish_output(True)
                    meter.saved += 1
                    record(job, output, "Saved")
            del data
            meter.finish_folder()
        report_ok = True
        if batch.index_path and batch.jobs:
            try:
                write_index(batch, outcomes, check)
                report.append(Message("job.report", path=batch.index_path))
            except (OSError, ValueError) as exc:
                report_ok = False
                report.append(Message("result.indexFailed", path=batch.index_path, error=diagnostic(exc)))
        batch.succeeded = bool(meter.saved and not meter.failed and not meter.skipped and report_ok)
    except (CapacityError, OutputConflict) as exc:
        report.insert(0, diagnostic(exc))
    except Cancelled:
        cancelled = True
        report.append(Message("result.cancel"))
    pending = sum(len(job.outputs) for job in batch.jobs) + len(batch.skips) - len(outcomes)
    summary = Message("result.summary", saved=meter.saved, skipped=meter.skipped, failed=meter.failed,
                      pending=pending, empty=len(batch.unmatched))
    if cancelled:
        summary = Joined([Message("cancelled"), summary], " · ")
    if meter.skipped:
        report.insert(0, Message("job.unverified"))
    summaries = [summary]
    for kind, key in (("xlsx", "result.xlsxVerified"), ("csv", "result.csvVerified")):
        verified = sum(out.kind == kind and status == "Saved" for _, out, status, _ in outcomes)
        if verified:
            summaries.append(Message(key, count=verified))
    if meter.seconds:
        summaries.append(Message(
            "result.timing", read=meter.seconds["read"],
            write=meter.seconds["xlsx"] + meter.seconds["csv"],
            verify=meter.seconds["verify_xlsx"] + meter.seconds["verify_csv"],
        ))
    return Joined([*summaries, "", *report])
