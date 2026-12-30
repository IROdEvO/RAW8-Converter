"""Export ETA checks with synthetic jobs and a controllable clock."""

import unittest
from pathlib import Path
from types import SimpleNamespace

from raw8.progress import ActiveClock, Progress


def job(scans, formats=("xlsx",), channels=("CH2",)):
    return SimpleNamespace(
        relative_name="Acquisition",
        files={serial: range(scans) for serial in channels},
        plan=SimpleNamespace(pixels={serial: range(10) for serial in channels}),
        outputs=[SimpleNamespace(kind=kind, serial=None, path=Path("run." + kind))
                 for kind in formats],
    )


class ProgressTests(unittest.TestCase):
    def start_batch(self, *jobs, skips=()):
        self.now = 0
        self.clock = ActiveClock(lambda: self.now)
        self.events = []
        batch = SimpleNamespace(jobs=jobs, skips=skips)
        self.meter = Progress(batch, self.events.append, self.clock)
        self.meter.begin(1, jobs[0])

    def write(self, output, cells, writing, verification):
        self.meter.writing(output)
        self.now += writing
        self.meter.advance(cells)
        self.meter.verifying(output)
        self.now += verification
        self.meter.finish_output(True)

    def test_csv_readback_in_forecast(self):
        self.check_readback("csv")

    def test_excel_readback_in_forecast(self):
        self.check_readback("xlsx")

    def check_readback(self, kind):
        first = job(10, (kind,))
        self.start_batch(first)
        output = first.outputs[0]
        self.now += 2
        self.meter.advance(10)
        self.meter.writing(output)
        self.now += 8
        self.meter.advance(100)
        self.meter.verifying(output)
        # Initially allow one extra pass at the format's measured writing speed.
        self.assertAlmostEqual(self.events[-1].seconds_left, 8)
        self.now += 2
        self.meter.advance(50)
        # Half of the readback took 2 s, so the remaining half needs 2 s.
        self.assertAlmostEqual(self.events[-1].seconds_left, 2)
        self.now += 2
        self.meter.advance(50)
        self.meter.finish_output(True)
        self.meter.finish_folder()
        self.assertAlmostEqual(self.events[-1].seconds_left, 0)

    def test_remaining_reads_in_total_across_unequal_folders(self):
        first, second = job(10), job(20)
        self.start_batch(first, second)
        self.now += 10
        self.meter.advance(5)
        update = self.events[-1]
        self.assertEqual(update.files_left, 25)
        self.assertEqual(update.files_per_second, 0.5)
        self.assertEqual(update.read_seconds_left, 50)
        self.assertIsNone(update.seconds_left)

        self.clock.pause(True)
        self.now += 60
        self.assertEqual(self.clock(), 10)
        self.clock.pause(False)
        self.now += 10
        self.meter.advance(5)
        self.assertEqual(self.events[-1].read_seconds_left, 40)
        self.write(first.outputs[0], 100, 5, 1)
        self.meter.finish_folder()
        # The second acquisition needs 40 s of reads, 10 s of writes and 2 s of checks.
        self.assertAlmostEqual(self.events[-1].seconds_left, 52)

        self.meter.begin(2, second)
        self.now += 20
        self.meter.advance(10)
        self.assertAlmostEqual(self.events[-1].seconds_left, 32)
        self.now += 20
        self.meter.advance(10)
        self.assertEqual(self.events[-1].files_left, 0)
        self.assertAlmostEqual(self.events[-1].seconds_left, 12)
        self.write(second.outputs[0], 200, 10, 2)
        self.meter.finish_folder()
        self.assertEqual(self.events[-1].seconds_left, 0)
        self.assertEqual(self.events[-1].overall, 1)

    def test_three_channels_read_once_for_two_formats(self):
        first, second = [job(2, ("xlsx", "csv"), ("CH2", "CH3", "CH4")) for _ in range(2)]
        self.start_batch(first, second)
        self.assertEqual(self.events[-1].files_left, 12)
        self.now += 6
        self.meter.advance(6)
        self.write(first.outputs[0], 60, 4, 1)
        self.write(first.outputs[1], 60, 2, 0.5)
        self.meter.finish_folder()
        self.assertEqual(self.events[-1].files_left, 6)
        self.assertEqual(self.events[-1].read_seconds_left, 6)
        self.assertAlmostEqual(self.events[-1].seconds_left, 13.5)

    def test_failed_folder_and_skipped_outputs_leave_no_pending_reads(self):
        first, second, skipped = job(10), job(5), job(20)
        self.start_batch(first, second, skips=[(skipped, skipped.outputs[0])])
        self.assertEqual(self.events[-1].files_left, 15)
        self.now += 10
        self.meter.advance(1)
        self.meter.finish_folder()
        self.assertEqual(self.events[-1].files_left, 5)
        self.assertIsNone(self.events[-1].read_seconds_left)
        self.meter.begin(2, second)
        self.now += 1
        self.meter.advance(1)
        self.assertEqual(self.events[-1].read_seconds_left, 4)
