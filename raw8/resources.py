"""Advisory capacity estimates and checks for a sequential conversion."""

import os
import shutil
import sys

from .localization import Message

MIB = 1024 ** 2


class CapacityError(ValueError):
    """Pause publication of further files when the destination is full."""


def output_bytes(job, output):
    # Allow for row labels, metadata, and a margin for variability in compression
    # and decimal length. No duplicate final file is needed for publication.
    channels = (output.serial,) if output.serial else job.files
    estimate = 16384
    for serial in channels:
        scans = len(job.files[serial])
        rows = len(job.plan.pixels[serial])
        estimate += rows * (40 + scans * (12 if output.kind == "xlsx" else 18))
        estimate += 128 * scans
    return estimate


def check_space(folder, estimate):
    available = shutil.disk_usage(folder).free
    required = estimate + max(MIB, estimate // 20)
    if available < required:
        raise CapacityError(Message("capacity.disk", path=folder, need=required / MIB,
                                    free=available / MIB))
    return required, available


def available_memory():
    """A snapshot, never a reservation. Unknown platforms retain normal operation."""
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                            ("physical", ctypes.c_uint64), ("free", ctypes.c_uint64),
                            ("page", ctypes.c_uint64), ("commit", ctypes.c_uint64),
                            ("virtual", ctypes.c_uint64), ("address", ctypes.c_uint64),
                            ("extended", ctypes.c_uint64)]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return min(status.free, status.commit, status.address)
        elif sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="ascii") as meminfo:
                for line in meminfo:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) * 1024
    except (AttributeError, OSError, ValueError):
        pass
    return None


def check_memory(job):
    # Retain one scope array per selected file. Allow overhead for Scan objects,
    # a sorted merged row map, metadata, one row of XML and compression buffers.
    needed = sum(len(paths) * (4 * len(job.grids[s]) + 640)
                 for s, paths in job.files.items())
    needed += 128 * job.plan.size + 1024 * max(map(len, job.files.values())) + 4 * MIB
    available = available_memory()
    if available is not None and needed > available:
        raise ValueError(Message("capacity.memory", need=needed / MIB, free=available / MIB))
