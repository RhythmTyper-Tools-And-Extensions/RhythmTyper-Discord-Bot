"""pp maths without the map file.

The game's formula is  strain * accuracy^5 * miss_penalty,  where strain only depends on
the difficulty and its speed mod. Stars come from the same number as strain, so stars or
any score give us strain, and strain gives the pp of every result on that difficulty.
Stars are often rounded, which makes a score the more exact of the two.
"""
import math
from dataclasses import dataclass, replace
from functools import lru_cache

MAX_TOP_PLAYS = 100


@dataclass(frozen=True)
class Formula:
    """The numbers in https://api.rhythmtyper.net/v2/formulas/pp/current and .../starRating/current.

    utils/upkeep.py swaps in new ones when the game changes them.
    """
    pp_version: str | None = "10.0.0"
    star_version: str | None = "10.0.0"
    scale: float = 12.27
    power: float = 1.02
    acc_power: float = 5
    miss_scale: float = 64
    miss_shift: float = 0.1
    miss_flat: float = 0.001
    nerf: float = 30
    nerf_notes: float = 0.02
    nerf_base: float = 0.13
    bend: float = 5  # above this many stars the scale is flattened
    curve: float = 0.4
    top_weight: float = 0.95


BUILT_IN = Formula()
_formula = BUILT_IN


def formula():
    return _formula


def use(new, **changes):
    global _formula
    _formula = replace(new, **changes)
    _miss_weight.cache_clear()


_JUDGED = ("perfect", "good", "ok", "miss")


@lru_cache(maxsize=4096)
def _miss_weight(count):
    f = _formula
    return sum(1 / (f.miss_scale * (i + f.miss_shift)) + f.miss_flat for i in range(count))


def note_total(judgments):
    return sum(judgments.get(k) or 0 for k in _JUDGED)


def _miss_penalty(misses, total):
    if not misses or not total:
        return 1.0
    kept = max(0.0, 1 - _miss_weight(misses) / _miss_weight(total))
    return kept ** (_formula.nerf / (total + 1 / _formula.nerf_notes) + _formula.nerf_base)


def strain_of(pp, accuracy, judgments):
    """The difficulty's strain from one score on it, or None if the score can't tell"""
    misses = judgments.get("miss") or 0
    factor = (accuracy / 100) ** _formula.acc_power * _miss_penalty(misses, note_total(judgments))
    if not pp or factor <= 0:
        return None
    return pp / factor


def strain_from_stars(stars):
    f = _formula
    density = stars if stars <= f.bend else f.bend * (stars / f.bend) ** (1 / f.curve)
    return (density * f.scale) ** f.power


def pp_for(strain, accuracy, misses=0, total=0):
    return strain * (accuracy / 100) ** _formula.acc_power * _miss_penalty(misses, total)


def accuracy_for(pp, strain):
    """The accuracy a full combo needs for this much pp, rounded up so that it's always enough. At most 100."""
    needed = 100 * (pp / strain) ** (1 / _formula.acc_power)
    return min(math.ceil(needed * 10 - 1e-6) / 10, 100.0)


def if_fc(pp, accuracy, judgments):
    """(pp, accuracy) had every miss been a perfect, or None if there's nothing to gain"""
    misses, total = judgments.get("miss") or 0, note_total(judgments)
    strain = strain_of(pp, accuracy, judgments)
    if not misses or strain is None:
        return None
    fc_accuracy = min(100.0, accuracy + 100 * misses / total)
    return pp_for(strain, fc_accuracy), fc_accuracy


def weighted_total(values, weight=None):
    weight = weight or _formula.top_weight
    best = sorted(values, reverse=True)[:MAX_TOP_PLAYS]
    return sum(value * weight ** i for i, value in enumerate(best))


def pp_needed(top_values, goal):
    """The pp one new play needs to bring the weighted total up to goal"""
    if weighted_total(top_values) >= goal:
        return 0.0
    low, high = 0.0, float(goal)
    for _ in range(60):
        middle = (low + high) / 2
        if weighted_total([*top_values, middle]) < goal:
            low = middle
        else:
            high = middle
    return high
