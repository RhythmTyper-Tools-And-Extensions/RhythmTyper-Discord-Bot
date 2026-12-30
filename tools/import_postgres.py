"""Copies the old Postgres/Supabase data into the bot's SQLite file.

    pip install asyncpg
    python tools/import_postgres.py main.env

Only reads from Postgres. Safe to run again: links and settings made in the new
bot since then are kept.
"""
import asyncio, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg, dotenv
import config
from utils import db


async def read_old(env):
    conn = await asyncpg.connect(
        host=env["PG_HOST"], port=int(env.get("PG_PORT") or 5432), user=env["PG_USER"],
        password=env["PG_PASS"], database=env["PG_DB"], timeout=20,
        statement_cache_size=0,  # Supabase's pooler can't do prepared statements
    )
    try:
        return (
            await conn.fetch("SELECT discord_id, userid, username, extract(epoch FROM linked_at)::bigint AS at FROM linked_users"),
            await conn.fetch("SELECT userid, peak_rank, extract(epoch FROM achieved_at)::bigint AS at FROM user_peak"),
            await conn.fetch("SELECT guild_id, channel_id, role_id FROM daily_config"),
        )
    finally:
        await conn.close()


def main():
    env_file = Path(sys.argv[1] if len(sys.argv) > 1 else config.ROOT / ".env")
    if not env_file.exists():
        sys.exit(f"{env_file} doesn't exist")
    links, peaks, daily = asyncio.run(read_old(dotenv.dotenv_values(env_file)))

    db.init_db()
    added = sum(db.execute("INSERT OR IGNORE INTO links VALUES (?, ?, ?, ?)",
                           r["discord_id"], r["userid"], r["username"], r["at"] or 0) for r in links)
    for r in peaks:
        db.update_peak(r["userid"], r["peak_rank"], r["at"])
    for r in daily:
        db.execute("INSERT OR IGNORE INTO daily_config (guild_id, channel_id, role_id) VALUES (?, ?, ?)",
                   int(r["guild_id"]), r["channel_id"] and int(r["channel_id"]), r["role_id"] and int(r["role_id"]))
    print(f"Links: {len(links)} found, {added} added. Peaks: {len(peaks)}. Daily settings: {len(daily)}.")
    print(f"Saved in {config.DB_PATH}")
    db.close_db()


if __name__ == "__main__":
    main()
