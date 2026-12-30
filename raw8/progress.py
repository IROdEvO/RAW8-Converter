"""Work-based progress bars and an independent, timed export forecast."""

from collections import Counter, deque
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from .localization import Message


class ActiveClock:
    """Shared by the monitor and conversion worker. Pauses do not count as I/O."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.origin = clock()
        self.paused_at = None

    def __call__(self):
        with self.lock:
            end = self.clock() if self.paused_at is None else self.paused_at
            return max(0, end - self.origin)

    def pause(self, paused):
        with self.lock:
            if paused and self.paused_at is None:
                self.paused_at = self.clock()
            elif not paused and self.paused_at is not None:
                self.origin += self.clock() - self.paused_at
                self.paused_at = None


@dataclass(frozen=True)
class Update:
    overall: float
    folder: float
    name: str
    position: int
    folders: int
    operation: str
    saved: int
    skipped: int
    failed: int
    detail: str
    seconds_left: float | None
    read_seconds_left: float | None
    files_left: int
    files_per_second: float | None


@dataclass(frozen=True)
class Phase:
    kind: str
    units: int
    # Fixed weights keep the progress bars monotonic. ETA uses active seconds.
    weight: float


def phases(job):
    # Read each selected source once, even for multiple formats and layouts.
    yield Phase("read", sum(map(len, job.files.values())), 1800)
    for output in job.outputs:
        serials = [output.serial] if output.serial else job.files
        cells = sum(len(job.files[s]) * len(job.plan.pixels[s]) for s in serials)
        weight = 3 if output.kind == "xlsx" else 1
        yield Phase(output.kind, cells, weight)
        yield Phase("verify_" + output.kind, cells, weight)


class Progress:
    def __init__(self, batch, send, clock=monotonic):
        self.send = send
        self.clock = clock
        self.schedule = [list(phases(job)) for job in batch.jobs]
        self.pending = Counter()
        self.measured = Counter()
        self.seconds = Counter()
        self.weights = []
        for steps in self.schedule:
            self.weights.append(sum(p.units * p.weight for p in steps))
            for p in steps:
                self.pending[p.kind] += p.units
        self.total = sum(self.weights)
        self.done = self.local = self.last = 0
        self.skipped = len(batch.skips)
        self.saved = self.failed = 0
        self.position = 0
        self.name = self.operation = ""

    def begin(self, i, job):
        self.position = i
        self.local = self.units = 0
        self.name = job.relative_name
        self.steps = deque(self.schedule[i - 1])
        self.started = self.clock()
        self.advance(0, Message("progress.start"), force=True)

    def _end_phase(self, success):
        phase = self.steps.popleft()
        now = self.clock()
        if success:
            self.measured[phase.kind] += phase.units
            self.seconds[phase.kind] += max(0, now - self.started)
        self.pending[phase.kind] -= phase.units
        self.local += phase.units * phase.weight
        self.units = 0
        self.started = now

    def writing(self, output):
        if self.steps[0].kind == "read":
            self._end_phase(True)
        self.advance(0, Message("progress.write", file=output.path.name), force=True)

    def verifying(self, output):
        self._end_phase(True)
        self.advance(0, Message("progress.verify", file=output.path.name), force=True)

    def finish_output(self, saved):
        # An error before verification skips both the write and its verification.
        if self.steps[0].kind in ("xlsx", "csv"):
            self._end_phase(False)
        self._end_phase(saved)

    def _forecast(self, now):
        remaining = self.pending.copy()
        measured = self.measured.copy()
        seconds = self.seconds.copy()
        active = self.steps[0].kind if self.steps else None
        elapsed = max(0, now - self.started)
        if active:
            remaining[active] -= self.units
            if self.units:
                measured[active] += self.units
                seconds[active] += elapsed

        rates = {k: seconds[k] / n for k, n in measured.items() if n and seconds[k] > 0}
        read_rate = rates.get("read")
        files_left = remaining["read"]
        reading = files_left * read_rate if read_rate else (None if files_left else 0)
        total = 0.0
        for kind, count in remaining.items():
            if not count:
                continue
            rate = rates.get(kind)
            if rate is None and kind.startswith("verify_"):
                # A first verification has no timings yet. Replace this allowance
                # with the observed verification duration as soon as it finishes.
                rate = rates.get(kind.removeprefix("verify_"), 0)
            if not rate:
                total = None
                break
            estimate = count * rate
            if active == kind and kind.startswith("verify_") and not self.units:
                estimate -= min(elapsed, self.steps[0].units * rate)
            total += estimate
        return total, reading, files_left, 1 / read_rate if read_rate else None

    def advance(self, units, operation="", detail="", force=False):
        self.units += units
        if operation:
            self.operation = operation
        now = self.clock()
        if not force and not detail and now - self.last < 0.12:
            return
        self.last = now
        local = self.local + (self.units * self.steps[0].weight if self.steps else 0)
        weight = self.weights[self.position - 1]
        self.send(Update(min(1, (self.done + local) / self.total),
                         min(1, local / weight), self.name, self.position,
                         len(self.weights), self.operation, self.saved, self.skipped,
                         self.failed, detail, *self._forecast(now)))

    def finish_folder(self):
        # A failed input invalidates the whole folder. Its remaining work is
        # no longer pending and must not train the measured rates.
        while self.steps:
            self._end_phase(False)
        self.local = self.weights[self.position - 1]
        self.advance(0, Message("progress.done"), force=True)
        self.done += self.local
