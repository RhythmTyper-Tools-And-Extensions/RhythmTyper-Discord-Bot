"""How things look in messages"""
from datetime import datetime, timezone

import discord

import config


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


def day(value):
    when = parse_time(value) if isinstance(value, str) else datetime.fromtimestamp(value, timezone.utc)
    return when.strftime("%d %b %Y").lstrip("0")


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


def hits(judgments):
    return "/".join(str(judgments.get(k) or 0) for k in ("perfect", "good", "ok", "miss"))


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
