"""The bot's own data, in one SQLite file.

Queries are plain function calls: each takes well under a millisecond on a file this
small, and there's no server that can pause, time out or drop the connection.
"""
import sqlite3, time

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
-- The farm maps, worked out again every day
CREATE TABLE IF NOT EXISTS farm_maps (
    map_id TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    speed TEXT NOT NULL,
    players INTEGER NOT NULL,
    ease REAL NOT NULL,
    found_at INTEGER NOT NULL,
    PRIMARY KEY (map_id, difficulty, speed)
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

def set_farm_maps(found):
    """found is what farm.Study.result gave"""
    now = int(time.time())
    _conn.execute("BEGIN")
    try:
        _conn.execute("DELETE FROM farm_maps")
        _conn.executemany("INSERT INTO farm_maps VALUES (?, ?, ?, ?, ?, ?)", [(*key, *value, now) for key, value in found.items()])
        _conn.execute("COMMIT")
    except Exception:
        _conn.execute("ROLLBACK")
        raise


def farm_maps():
    return {(r["map_id"], r["difficulty"], r["speed"]): (r["players"], r["ease"]) for r in fetch("SELECT * FROM farm_maps")}


def set_channel_map(channel_id, map_id, difficulty=None):
    execute("INSERT OR REPLACE INTO channel_maps VALUES (?, ?, ?)", channel_id, map_id, difficulty)


def get_channel_map(channel_id):
    return fetchrow("SELECT map_id, difficulty FROM channel_maps WHERE channel_id = ?", channel_id)
