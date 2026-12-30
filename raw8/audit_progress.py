"""Progress and active-time estimates for a fresh saved-data check."""

from collections import Counter
from dataclasses import dataclass

from .localization import Message


# Initial seconds per source, saved byte or metadata check. Fixed weights
# keep the bars monotonic. Actual timings replace these rates in the ETA.
INITIAL = {"raw": 0.0007, "xlsx": 1 / 1_400_000, "csv": 1 / 20_000_000,
           "report": 0.001, "final": 0.0001}


def saved_bytes(stamp):
    return max(1, stamp[2]) if stamp else 1


@dataclass(frozen=True)
class AuditUpdate:
    overall: float
    folder: float
    name: str
    position: int
    folders: int
    operation: Message
    counts: Message
    detail: Message | None
    seconds_left: float
    read_seconds_left: float | None
    files_left: int
    files_per_second: float | None


class AuditProgress:
    def __init__(self, records, result, send, clock):
        self.send, self.clock, self.result = send, clock, result
        self.pending = Counter()
        self.measured = Counter()
        self.seconds = Counter()
        self.weights = []
        self.outputs = self.processed = 0
        for spec in records:
            work = Counter(raw=len(spec.sources), report=int(bool(spec.index)),
                           xlsx=sum(saved_bytes(s) for _, s in spec.books.values()),
                           csv=sum(saved_bytes(s) for _, s, _ in spec.csvs.values()))
            self.pending.update(work)
            self.weights.append(sum(n * INITIAL[k] for k, n in work.items()))
            self.outputs += len(spec.books) + len(spec.csvs)
        self.pending["final"] = len(records) + self.pending["raw"] + self.outputs + self.pending["report"]
        self.total = sum(self.weights) + INITIAL["final"] * self.pending["final"]
        self.done = self.last = 0

    def begin(self, position, spec):
        self.position, self.name = position, str(spec.folder)
        self.local = 0
        self.start("raw", len(spec.sources), Message("progress.start"))

    def start(self, kind, units, operation):
        self.kind, self.units, self.started = kind, units, self.clock()
        self.operation = operation
        self.fraction = 0
        self.update(0, force=True)

    def final_checks(self):
        self.start("final", self.pending["final"], Message("audit.final"))

    def update(self, fraction, *, path=None, detail=None, force=False):
        now = self.clock()
        if not force and now - self.last < 0.15:
            return
        self.last = now
        self.fraction = fraction = max(self.fraction, min(1, fraction))
        active = self.units * fraction
        work = active * INITIAL[self.kind]
        remaining = self.pending.copy()
        remaining[self.kind] -= active
        rates = INITIAL.copy()
        for key in rates:
            measured = self.measured[key] + (active if key == self.kind else 0)
            elapsed = self.seconds[key]
            if key == self.kind and active:
                elapsed += now - self.started
            if measured and elapsed:
                rates[key] = elapsed / measured
        left = round(remaining["raw"])
        speed = 1 / rates["raw"] if self.measured["raw"] or (self.kind == "raw" and active) else None
        operation = self.operation
        if path is not None:
            operation = Message("audit.read", file=path.name, current=round(active), total=self.units)
        elif self.kind in ("xlsx", "csv"):
            operation = Message("audit.progress", percent=fraction, file=self.operation)
        r = self.result
        counts = Message("audit.live", current=self.processed, total=self.outputs,
                         values=r.values, errors=r.errors, unavailable=r.unavailable)
        folder = 1 if self.kind == "final" else (self.local + work) / self.weights[self.position - 1]
        # Reserve 100% until the final file identity checks have finished.
        overall = 1 if self.kind == "final" and fraction == 1 else min(0.999, (self.done + work) / self.total)
        self.send(AuditUpdate(overall, min(1, round(folder, 12)), self.name, self.position,
                              len(self.weights), operation, counts, detail,
                              sum(n * rates[k] for k, n in remaining.items()),
                              left / speed if speed else None, left, speed))

    def finish(self, detail=None, measured=True):
        if self.kind in ("xlsx", "csv"):
            self.processed += 1
        elif self.kind == "raw" and detail:
            self.operation = detail
        self.update(1, detail=detail, force=True)
        if measured:
            self.seconds[self.kind] += self.clock() - self.started
            self.measured[self.kind] += self.units
        self.pending[self.kind] -= self.units
        work = self.units * INITIAL[self.kind]
        self.local += work
        self.done += work
