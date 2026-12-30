"""pp maths without the map file.

The game's formula is  strain * accuracy^5 * miss_penalty,  where strain only depends on
the difficulty and its speed mod. So any score gives us strain, and strain gives the
exact pp of every other result on that difficulty.
"""
from functools import lru_cache

# The formula this file copies. If the game moves on, estimates hide until it's updated:
# https://api.rhythmtyper.net/v2/formulas/pp/current
FORMULA_VERSION = "10.0.0"

TOP_PLAY_WEIGHT = 0.95
MAX_TOP_PLAYS = 100

_JUDGED = ("perfect", "good", "ok", "miss")


@lru_cache(maxsize=4096)
def _miss_weight(count):
    return sum(1 / (64 * (i + 0.1)) + 0.001 for i in range(count))


def note_total(judgments):
    return sum(judgments.get(k) or 0 for k in _JUDGED)


def _miss_penalty(misses, total):
    if not misses or not total:
        return 1.0
    kept = max(0.0, 1 - _miss_weight(misses) / _miss_weight(total))
    return kept ** (30 / (total + 50) + 0.13)


def strain_of(pp, accuracy, judgments):
    """The difficulty's strain from one score on it, or None if the score can't tell"""
    misses = judgments.get("miss") or 0
    factor = (accuracy / 100) ** 5 * _miss_penalty(misses, note_total(judgments))
    if not pp or factor <= 0:
        return None
    return pp / factor


def pp_for(strain, accuracy, misses=0, total=0):
    return strain * (accuracy / 100) ** 5 * _miss_penalty(misses, total)


def if_fc(pp, accuracy, judgments):
    """(pp, accuracy) had every miss been a perfect, or None if there's nothing to gain"""
    misses, total = judgments.get("miss") or 0, note_total(judgments)
    strain = strain_of(pp, accuracy, judgments)
    if not misses or strain is None:
        return None
    fc_accuracy = min(100.0, accuracy + 100 * misses / total)
    return pp_for(strain, fc_accuracy), fc_accuracy


def weighted_total(values):
    best = sorted(values, reverse=True)[:MAX_TOP_PLAYS]
    return sum(value * TOP_PLAY_WEIGHT ** i for i, value in enumerate(best))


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
