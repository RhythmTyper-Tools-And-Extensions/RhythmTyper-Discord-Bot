"""Mod names and what they do to a map, the same as the game's shared/scoring code"""
import re

from utils.errors import UserError

KNOWN = ("NC", "DT", "HT", "DC", "NF", "SD", "PF", "AT", "RV", "RD", "MH", "MV", "TS", "CR", "CO")
UNRANKED = ("AT", "RV", "RD", "MH", "MV", "TS", "CR", "CO")

# Boards treat these as the same mod
_SAME = {"NC": "DT", "DC": "HT"}


def parse(text):
    """'+ncsd' -> ['NC', 'SD'], '+nm' -> []"""
    letters = re.sub(r"[^A-Z]", "", text.upper())
    if letters in ("", "NM"):
        return []
    mods = [letters[i:i + 2] for i in range(0, len(letters), 2)]
    bad = [m for m in mods if m not in KNOWN]
    if bad:
        raise UserError(f"I don't know the mod `{bad[0]}`. Try `+NC`, `+HT`, `+SD` or `+NM`.")
    return list(dict.fromkeys(mods))


def label(mods):
    return "+" + ("".join(mods) or "NM")


def same(wanted, mods):
    """Whether a play fits a mod filter. SD and PF are ignored unless asked for, like in game."""
    def group(names):
        return {_SAME.get(m, m) for m in names if m != "AT"}
    wanted, mods = group(wanted), group(mods)
    if not wanted & {"SD", "PF"}:
        mods -= {"SD", "PF"}
    return wanted == mods


def rate(mods, settings=None):
    if settings and isinstance(settings.get("rate"), (int, float)):
        return settings["rate"]
    if "NC" in mods or "DT" in mods:
        return 1.5
    if "HT" in mods or "DC" in mods:
        return 0.75
    return 1.0


def _suffix(mods):
    return {1.5: "NC", 0.75: "HT"}.get(rate(mods), "")


def stars(difficulty, mods=()):
    return difficulty.get("starRating" + _suffix(mods)) or difficulty.get("starRating") or 0


def od(difficulty, mods=()):
    value = difficulty.get("overallDifficulty" + _suffix(mods))
    return difficulty.get("overallDifficulty") if value is None else value
