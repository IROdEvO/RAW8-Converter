"""Optional local fixtures. Run explicitly. Only creates a new demo_data folder."""

import math
from pathlib import Path
from struct import pack_into


def fixture(path, serial, grid, values):
    count = len(grid)
    if not count or count != len(values) or not 1 <= len(serial) <= 10:
        raise ValueError("Invalid synthetic spectrum")
    data = bytearray(328 + count * 16)
    data[:6] = b"AVS84\x01"
    pack_into("<I", data, 6, len(data) - 16)
    pack_into("<10s", data, 14, serial.encode("ascii"))
    pack_into("<HHf", data, 89, 0, count - 1, 1.5)
    pack_into("<I", data, 101, 1)
    pack_into(f"<{count}f", data, 328, *grid)
    pack_into(f"<{count}f", data, 328 + 4 * count, *values)
    with path.open("xb") as out:
        out.write(data)


def main():
    root = Path(__file__).resolve().parent / "demo_data"
    if root.exists():
        raise SystemExit("demo_data already exists. No files were changed.")
    root.mkdir()
    endpoints = [(320.0, 480.0), (450.0, 710.0), (680.0, 900.0)]
    for run, last in (("Run_01", 30), ("Set_A/Run_02", 30), ("Set_A/Run_03", 20)):
        folder = root / run
        folder.mkdir(parents=True)
        for channel, (low, high) in enumerate(endpoints, 1):
            serial = f"CH{channel}"
            grid = [low + (high - low) * i / 511 for i in range(512)]
            for n in range(1, last + 1):
                values = [(60 + 6 * math.sin(x + n / 10) +
                           sum(1400 * math.exp(-((x - peak) / 1.35) ** 2)
                               for peak in (393, 464, 589, 692, 777))) *
                          (1 + channel / 15 + n / 100) for x in grid]
                fixture(folder / f"{serial}_{n:04d}.Raw8", serial, grid, values)
    print(f"Synthetic data created in {root}")


if __name__ == "__main__":
    main()
