"""Read-only comparison of two trusted RAW8 Converter export trees."""

import argparse
import os
import re
import stat
from pathlib import Path
from zipfile import BadZipFile, ZipFile

BLOCK = 1024 * 1024
INDEX = re.compile(r"conversion_index(?:_\d{8}_\d{6}_\d{6})?\.csv", re.I)


def inventory(root):
    if not root.is_dir():
        raise ValueError(f"Expected a directory at {root}")
    files = {}
    pending = [root]
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f"Redirected path in export tree — {path}")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif path.suffix.lower() in (".csv", ".xlsx"):
                if INDEX.fullmatch(path.name):
                    continue  # reports include destination-specific paths
                if not stat.S_ISREG(info.st_mode) or not info.st_size:
                    raise ValueError(f"Empty or invalid export — {path}")
                files[path.relative_to(root)] = path
    return files


def compare_streams(first, second, name):
    offset = 0
    while True:
        left = first.read(BLOCK)
        right = second.read(BLOCK)
        if left != right:
            delta = next((i for i, (x, y) in enumerate(zip(left, right)) if x != y),
                         min(len(left), len(right)))
            raise ValueError(f"Difference in {name} at uncompressed byte {offset + delta}")
        if not left:
            return
        offset += len(left)


def compare_file(first, second):
    if os.path.samefile(first, second):
        raise ValueError(f"Both paths point to the same file — {first}")
    if first.suffix.lower() == ".csv":
        with first.open("rb") as left, second.open("rb") as right:
            compare_streams(left, right, first.name)
        return
    with ZipFile(first) as left, ZipFile(second) as right:
        names = set(left.namelist())
        if (names != set(right.namelist()) or len(names) != len(left.infolist())
                or len(names) != len(right.infolist()) or "xl/worksheets/sheet1.xml" not in names):
            raise ValueError(f"Missing, extra or duplicate workbook components in {first.name}")
        for name in sorted(names):
            with left.open(name) as a, right.open(name) as b:
                compare_streams(a, b, f"{first.name} / {name}")


def compare(baseline, candidate):
    if baseline == candidate or baseline in candidate.parents or candidate in baseline.parents:
        raise ValueError("Choose two distinct, non-overlapping export directories.")
    originals, current = inventory(baseline), inventory(candidate)
    if not originals:
        raise ValueError("No reference data exports found.")
    if originals.keys() != current.keys():
        missing = sorted(originals.keys() - current.keys())
        extra = sorted(current.keys() - originals.keys())
        raise ValueError(f"Missing {len(missing)} and unexpected {len(extra)} files. "
                         f"First unmatched path — {(missing or extra)[0]}")
    for name in sorted(originals):
        compare_file(originals[name], current[name])
    return len(originals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    try:
        count = compare(args.baseline.resolve(strict=True), args.candidate.resolve(strict=True))
    except (OSError, ValueError, BadZipFile) as exc:
        parser.exit(1, f"FAIL — {exc}\n")
    print(f"PASS — {count} exports match the reference. ZIP packaging and conversion reports excluded.")
