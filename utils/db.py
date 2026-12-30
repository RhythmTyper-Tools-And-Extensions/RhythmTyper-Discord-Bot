"""The bot's own data, in one SQLite file.

Queries are plain function calls: each takes well under a millisecond on a file this
small, and there's no server that can pause, time out or drop the connection.
"""
import json, sqlite3, time

import config

_conn: sqlite3.Connection | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    discord_id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL UNIQUE,
    username TEXT NOT NULL,
    linked_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS link_codes (
    discord_id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    username TEXT NOT NULL,
    code TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS peaks (
    user_id TEXT PRIMARY KEY,
    rank INTEGER NOT NULL,
    achieved_at INTEGER NOT NULL
);
-- Linked people who used the bot in a server, for the server leaderboard
CREATE TABLE IF NOT EXISTS guild_members (
    guild_id INTEGER NOT NULL,
    discord_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, discord_id)
);
-- The last map each channel talked about, for >compare
CREATE TABLE IF NOT EXISTS channel_maps (
    channel_id INTEGER PRIMARY KEY,
    map_id TEXT NOT NULL,
    difficulty TEXT
);
CREATE TABLE IF NOT EXISTS daily_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER,
    role_id INTEGER,
    last_posted TEXT
);
CREATE TABLE IF NOT EXISTS daily_maps (
    day TEXT PRIMARY KEY,
    map_id TEXT NOT NULL
);
-- The farm maps and the top plays they came from, worked out again every day. One row.
DROP TABLE IF EXISTS farm_maps;
CREATE TABLE IF NOT EXISTS farm_study (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    found_at INTEGER NOT NULL,
    data TEXT NOT NULL
);
-- The farm maps somebody was already shown for a player
CREATE TABLE IF NOT EXISTS farm_seen (
    discord_id INTEGER NOT NULL,
    user_id TEXT NOT NULL,
    map_id TEXT NOT NULL,
    PRIMARY KEY (discord_id, user_id, map_id)
);
-- What the owner was already told, so a restart doesn't repeat it
CREATE TABLE IF NOT EXISTS notices (
    key TEXT PRIMARY KEY,
    told_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trackers (
    channel_id INTEGER NOT NULL,
    user_id TEXT NOT NULL,
    guild_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    top INTEGER NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (channel_id, user_id)
);
"""


def init_db(path=None):
    global _conn
    if _conn:
        return
    path = path or config.DB_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(path, isolation_level=None)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode = WAL")
    _conn.execute("PRAGMA synchronous = NORMAL")
    _conn.executescript(_SCHEMA)


def close_db():
    global _conn
    if _conn:
        _conn.close()
    _conn = None


def execute(query, *args):
    """Runs a write and returns how many rows it changed"""
    return _conn.execute(query, args).rowcount


def fetchrow(query, *args):
    return _conn.execute(query, args).fetchone()


def fetch(query, *args):
    return _conn.execute(query, args).fetchall()


# --- Links -----------------------------------------------------------------

def get_link(discord_id):
    return fetchrow("SELECT user_id, username FROM links WHERE discord_id = ?", discord_id)


def set_link(discord_id, user_id, username):
    # Whoever verified last owns the account, so it moves off any older Discord account
    execute("DELETE FROM links WHERE user_id = ? AND discord_id <> ?", user_id, discord_id)
    execute(
        """INSERT INTO links (discord_id, user_id, username, linked_at) VALUES (?, ?, ?, ?)
           ON CONFLICT (discord_id) DO UPDATE
           SET user_id = excluded.user_id, username = excluded.username, linked_at = excluded.linked_at""",
        discord_id, user_id, username, int(time.time()),
    )
    execute("DELETE FROM link_codes WHERE discord_id = ?", discord_id)


def remember_member(guild_id, discord_id):
    if get_link(discord_id):
        execute("INSERT OR IGNORE INTO guild_members VALUES (?, ?)", guild_id, discord_id)


# --- Peaks -----------------------------------------------------------------

def update_peak(user_id, rank, achieved_at):
    """Keeps the better of the stored and given rank, and returns (rank, achieved_at)"""
    execute(
        """INSERT INTO peaks VALUES (?, ?, ?) ON CONFLICT (user_id) DO UPDATE
           SET rank = excluded.rank, achieved_at = excluded.achieved_at
           WHERE excluded.rank < peaks.rank""",
        user_id, rank, achieved_at,
    )
    return tuple(fetchrow("SELECT rank, achieved_at FROM peaks WHERE user_id = ?", user_id))


# --- The channel's last map ------------------------------------------------

def set_farm_study(found, players):
    """found is what farm.Study.result gave, players is Study.players"""
    charts = {}  # every chart once, and numbers for it after that
    for chart in [*found, *(chart for _, theirs in players for chart in theirs)]:
        charts.setdefault(tuple(chart), len(charts))
    data = {"charts": list(charts), "found": [[charts[chart], *value] for chart, value in found.items()],
            "players": [[user_id, [charts[chart] for chart in theirs]] for user_id, theirs in players]}
    execute("INSERT OR REPLACE INTO farm_study VALUES (1, ?, ?)", int(time.time()), json.dumps(data, separators=(",", ":")))


def farm_study():
    """(found, players) as given to set_farm_study, or None before the first one"""
    row = fetchrow("SELECT data FROM farm_study")
    if not row:
        return None
    data = json.loads(row["data"])
    charts = [tuple(chart) for chart in data["charts"]]
    return ({charts[i]: tuple(value) for i, *value in data["found"]},
            [(user_id, [charts[i] for i in theirs]) for user_id, theirs in data["players"]])


def farm_seen(discord_id, user_id):
    return {r["map_id"] for r in fetch("SELECT map_id FROM farm_seen WHERE discord_id = ? AND user_id = ?", discord_id, user_id)}


def add_farm_seen(discord_id, user_id, map_ids):
    for map_id in map_ids:
        execute("INSERT OR IGNORE INTO farm_seen VALUES (?, ?, ?)", discord_id, user_id, map_id)


def forget_farm_seen(discord_id, user_id=None, map_ids=()):
    """Everything they were shown, or only some maps for one player"""
    if user_id is None:
        execute("DELETE FROM farm_seen WHERE discord_id = ?", discord_id)
    for map_id in map_ids:
        execute("DELETE FROM farm_seen WHERE discord_id = ? AND user_id = ? AND map_id = ?", discord_id, user_id, map_id)


def set_channel_map(channel_id, map_id, difficulty=None):
    execute("INSERT OR REPLACE INTO channel_maps VALUES (?, ?, ?)", channel_id, map_id, difficulty)


def get_channel_map(channel_id):
    return fetchrow("SELECT map_id, difficulty FROM channel_maps WHERE channel_id = ?", channel_id)
