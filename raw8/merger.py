"""Plan on calibrated native pixels. Both preview and writers use these bounds."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from math import isfinite
from typing import Literal

from .localization import Message


# Order in the merged-channel menu. Keep "auto" for existing midpoint callers.
METHODS = {
    "next": "Prefer next channel",
    "auto": "Split at midpoint",
    "previous": "Prefer previous channel",
    "manual": "Manual",
    "keep": "Keep all",
}
ManualCut = float | Literal["next", "previous"]


@dataclass(frozen=True)
class Join:
    left: str
    right: str
    low: float
    high: float

    @property
    def midpoint(self):
        return (self.low + self.high) / 2


@dataclass
class Plan:
    method: str
    pixels: dict[str, range]
    cuts: dict[Join, float]
    notes: list[str]
    next_at_cut: set[Join] = field(default_factory=set)

    @property
    def label(self):
        return METHODS.get(self.method, "Separate channels")

    def rule(self, join):
        if join in self.next_at_cut:
            return f"{join.left} < cut, {join.right} >= cut"
        return f"{join.left} <= cut, {join.right} > cut"

    @property
    def size(self):
        return sum(map(len, self.pixels.values()))

    def rows(self, grids):
        # Stable tie break by serial, then original pixel number.
        return sorted((grids[s][i], s, i) for s, indices in self.pixels.items()
                      for i in indices)


def overlaps(grids):
    order = sorted(grids, key=lambda s: (grids[s][0], s))
    joins, notes = [], []
    for i, (a, b) in enumerate(zip(order, order[1:])):
        low, high = grids[b][0], grids[a][-1]
        if low > high:
            notes.append(Message("merge.pairGap", left=a, right=b, low=high, high=low))
            continue
        if grids[a][0] == low or grids[b][-1] <= high:
            raise ValueError(Message("merge.inside", left=a, right=b))
        if i + 2 < len(order) and grids[order[i + 2]][0] <= high:
            raise ValueError(Message("merge.three"))
        joins.append(Join(a, b, low, high))
    return joins, notes


def plan_pixels(grids, method, manual: dict[Join, ManualCut] | None = None):
    if (method != "separate" and method not in METHODS) or not grids:
        raise ValueError(Message("merge.none"))
    pixels = {s: range(len(grid)) for s, grid in grids.items()}
    if method == "separate":
        return Plan(method, pixels, {}, [])
    if method == "keep":
        notes = []
        end = None
        for grid in sorted(grids.values(), key=lambda g: g[0]):
            if end is not None and grid[0] > end:
                notes.append(Message("merge.gap", low=end, high=grid[0]))
            end = grid[-1] if end is None else max(end, grid[-1])
        return Plan(method, pixels, {}, notes)
    joins, notes = overlaps(grids)
    cuts = {}
    next_at_cut = set()
    for join in joins:
        choice = (manual or {}).get(join) if method == "manual" else method
        if choice == "next":
            # First native sample of the incoming detector is included, even on a tie.
            cut = join.low
            next_at_cut.add(join)
        elif choice == "previous":
            cut = join.high
        elif method == "auto":
            cut = join.midpoint
        elif isinstance(choice, (float, int)) and isfinite(choice) and join.low <= choice <= join.high:
            cut = choice
        else:
            raise ValueError(Message("merge.invalid", left=join.left, right=join.right))
        cuts[join] = cut
        a, b = join.left, join.right
        # Use the same insertion side on both grids. Preserve the opposite
        # boundary already set by the other join of a middle channel.
        split = bisect_left if join in next_at_cut else bisect_right
        pixels[a] = range(pixels[a].start, split(grids[a], cut))
        pixels[b] = range(split(grids[b], cut), pixels[b].stop)
    if not all(pixels.values()):
        raise ValueError(Message("merge.lost"))
    return Plan(method, pixels, cuts, notes, next_at_cut)
