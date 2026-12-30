"""How things look in messages"""
from datetime import datetime, timezone

import discord

import config
from utils import mods as modlib
from utils.flags import flag_url


def escape(text, limit=60):
    """User-written text that's safe inside an embed or a [link](...)"""
    text = " ".join(str(text or "Unknown").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return discord.utils.escape_markdown(text).replace("[", "［").replace("]", "］")


def map_url(map_id):
    return f"{config.SITE_URL}/map/{map_id}"


def user_url(user_id):
    return f"{config.SITE_URL}/user/{user_id}"


def score_url(score_id):
    return f"{config.SITE_URL}/score/{score_id}"


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def ago(value):
    when = parse_time(value) if isinstance(value, str) else datetime.fromtimestamp(value, timezone.utc)
    return f"<t:{int(when.timestamp())}:R>"


def day(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%d %b %Y").lstrip("0")


def length(seconds):
    minutes, seconds = divmod(int(round(seconds or 0)), 60)
    return f"{minutes}:{seconds:02d}"


def map_length(map_data):
    """Seconds. Older maps have no duration of their own, only their difficulties do."""
    return map_data["duration"] or max((d["length"] or 0 for d in map_data["difficulties"]), default=0)


def number(value):
    """1 -> 1, 7.78 -> 7.78, 9.5000001 -> 9.5"""
    return f"{value or 0:.2f}".rstrip("0").rstrip(".")


def pp(value):
    return f"{value or 0:,.2f}pp"


def grade(name):
    return config.grade_emojis.get(name) or f"**{name or '?'}**"


def flag(country):
    return ":flag_white:" if not country or country == "XX" else f":flag_{country.lower()}:"


def hits(judgments):
    return "/".join(str(judgments.get(k) or 0) for k in ("perfect", "good", "ok", "miss"))


def player_author(embed, profile):
    country = profile["country"]
    rank = f"#{profile['globalRank']:,}"
    if profile.get("countryRank"):
        rank += f" {country}#{profile['countryRank']:,}"
    embed.set_author(
        name=f"{profile['username']}: {pp(profile['totalPP'])} ({rank})",
        url=user_url(profile["userId"]),
        icon_url=flag_url(country),
    )


def play_line(play, details=None):
    """Two lines for one play in a list. `details` is that map's entry from api.map_details"""
    difficulty = find_difficulty((details or {}).get("difficulties"), play["diff"])
    star = f" {modlib.stars(difficulty, play['mods']):.2f}★" if difficulty else ""
    misses = play["judgments"].get("miss") or 0
    worth = f"**{pp(play['pp'])}**" if play.get("pp") else "**no pp**"
    return (
        f"[{escape(play['bt'], 45)}]({map_url(play['bid'])}) **{escape(play['diff'], 30)}** "
        f"{modlib.label(play['mods'])}{star}\n"
        f"{grade(play['gr'])} {worth} • {play['acc']:.2f}% • x{play['cb']:,} • "
        f"{f'{misses} miss' if misses else 'FC'} • [{ago(play['at'])}]({score_url(play['sid'])})"
    )


def find_difficulty(difficulties, name):
    """Exact name first, then ignoring case, then part of the name"""
    difficulties, wanted = difficulties or [], (name or "").lower()
    tests = (lambda d: d["name"] == name, lambda d: d["name"].lower() == wanted,
             lambda d: wanted and wanted in d["name"].lower())
    for test in tests:
        found = next((d for d in difficulties if test(d)), None)
        if found:
            return found
    return None


def error_embed(message):
    return discord.Embed(description=message, colour=0xEF4444)
