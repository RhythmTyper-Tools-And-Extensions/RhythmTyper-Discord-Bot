"""Reads osu-bot style arguments: >top alan +NC -s acc 3"""
import re, shlex
from dataclasses import dataclass, field

from utils import mods as modlib
from utils.errors import UserError

MENTION = re.compile(r"^<@!?(\d+)>$")
MAP_LINK = re.compile(r"rhythmtyper\.net/(?:beat)?map/([\w-]+)", re.I)
USER_LINK = re.compile(r"rhythmtyper\.net/user/([\w-]+)", re.I)

_FLAGS = {
    "-i": "index", "-index": "index",
    "-s": "sort", "-sort": "sort",
    "-c": "country", "-country": "country",
    "-d": "difficulty", "-diff": "difficulty",
    "-t": "top", "-top": "top",
}


@dataclass
class Args:
    words: list = field(default_factory=list)
    mods: list | None = None  # None is any mods, [] is no mods
    index: int | None = None
    sort: str | None = None
    country: str | None = None
    difficulty: str | None = None
    top: int | None = None
    map_id: str | None = None

    @property
    def text(self):
        return " ".join(self.words) or None

    @property
    def user(self):
        """The player, for commands that take one. Usernames never hold spaces."""
        if len(self.words) > 1:
            raise UserError(f"I expected one username but got `{self.text}`.")
        return self.words[0] if self.words else None


def _number(value, name):
    if not value.isdigit() or not 0 < int(value) <= 10000:
        raise UserError(f"`{name}` needs a number, like `{name} 3`.")
    return int(value)


def parse(text):
    try:
        lexer = shlex.shlex(text or "", posix=True, punctuation_chars=False)
        lexer.whitespace_split, lexer.commenters, lexer.quotes = True, "", '"'
        lexer.escape = ""
        tokens = list(lexer)
    except ValueError:  # an unclosed quote
        tokens = (text or "").replace('"', "").split()

    args = Args()
    tokens = iter(tokens)
    for token in tokens:
        name = _FLAGS.get(token.lower())
        if name:
            value = next(tokens, None)
            if value is None:
                raise UserError(f"`{token}` needs a value after it.")
            setattr(args, name, _number(value, token) if name in ("index", "top") else value)
        elif re.fullmatch(r"\+[A-Za-z]+", token):
            args.mods = modlib.parse(token)
        elif MAP_LINK.search(token):
            args.map_id = MAP_LINK.search(token).group(1)
        elif re.fullmatch(r"[1-9]\d?", token) and args.index is None:
            args.index = int(token)  # usernames have at least 3 characters, so this can't be one
        else:
            args.words.append(token)
    return args
