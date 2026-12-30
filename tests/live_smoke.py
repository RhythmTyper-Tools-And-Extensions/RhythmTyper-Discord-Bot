"""Runs every command against the real RhythmTyper API, without logging in to Discord.

    python -m tests.live_smoke [show]

Real slash and prefix payloads go through py-cord, only the replies are caught.
"show" prints them too. Calls starting with ! are meant to be refused politely.
"""
import asyncio, contextvars, re, sys
from pathlib import Path

import discord
from discord.ext import bridge

import config
from main import create_bot
from utils import api, checks, db, farm
from utils.errors import UserError
from utils.views import Card

SHOW = "show" in sys.argv
# "save=folder" keeps every first picture, to look at
SAVE = next((a[5:] for a in sys.argv if a.startswith("save=")), None)
# As long as real ids, since py-cord checks that in mentions
ME, OTHER, GUILD, CHANNEL = 10 ** 17 + 1, 10 ** 17 + 2, 2 * 10 ** 17, 3 * 10 ** 17
ROLE = 4 * 10 ** 17
MAP = "8y30cbjfxr6u"

PREFIX = [
    "help", "help map", "help c", "help maps", "!help nonsense", "ping", "uptime", "status", "u", "u NuzzyBat", f"u <@{OTHER}>", "!profile nobody_has_this", "rs", "rs +NC 2",
    "rs relikOS", "!rs -i 5000", "top", "top +NC -s acc", "top relikOS 3", "top stars=9", "top relikOS +NC length<1:00 stars>7 -s acc", "top 1 stars=8", "rb stars>8", "!top stars>15", "!top sort=new", "!top stars=nine", "!top -s nonsense", "rb", "firsts", "snipes",
    "whatif 200", "wi 400 relikOS", "!wi abc", "!wi", "pp 4000", "pp 10", "compare relikOS", "pc Alan1234 NuzzyBat", "!compare",
    "!cs Alan1234", "m kizuna", "m 2 phut hon", "!m zzzzqqqq", "m fredom dive", "m stars>6 stars<6.5 bpm>180 length<1:30", "m sort=new status=ranked", "m keys=40 od>7 -s stars",
    "!m stars>abc", "!m stars>8 stars<3", "!m status=cool", "m king status=ranked", f"m https://rhythmtyper.net/map/{MAP}", "m", "mlb", "mlb +NC -s pp",
    "mlb Hard", "!mlb nodiff", f"mlb https://rhythmtyper.net/beatmap/{MAP}", "c", "c relikOS",
    f"c https://rhythmtyper.net/map/{MAP}", "rec", "rec andrew", "rec NuzzyBat", "rec TeaShrimp", "rec winterries", "rec +NM length<1:30", "rec improve", "rec improve +NC stars<7 relikOS", "!rec +RD", "!rec status=loved", "!rec stars>20", "farm", "farm +NC", "farm", "farm reset", "f 180 relikOS", "!f 900 +HT relikOS", "farm +DT length<1:00 bpm>200", "!farm +RD", "!farm status=loved", "lb", "lb US", "lb score 45", "!lb zz", "slb", "tp", "countries", "daily", "account", "search kizuna",
    "track relikOS -top 20", "tracked", "untrack relikOS", "!untrack relikOS", f"setdaily <#{CHANNEL}>", "stopdaily",
    "!link Alan1234", "notacommand",
]
SLASH = [
    ("profile", {}), ("profile", {"user": "relikOS"}), ("recent", {"index": 2}), ("recent", {"mods": "NC"}),
    ("top", {"sort": "date", "mods": "nm"}), ("top", {"filters": "stars>9"}), ("top", {"filters": "bpm>250", "sort": "acc"}), ("!top", {"filters": "nonsense"}), ("top", {"user": f"<@{OTHER}>", "index": 1}),
    ("scores", {"map": f"https://rhythmtyper.net/map/{MAP}", "difficulty": "ck you"}), ("!scores", {"map": "junk"}),
    ("firsts", {}), ("snipes", {}), ("compare", {"player": "relikOS"}), ("compare", {"player": "relikOS", "other": "NuzzyBat"}),
    ("whatif", {"pp": 250.5}), ("pp", {"goal": 3700}), ("map", {"search": "king", "status": "ranked"}), ("map", {}),
    ("map", {"min_stars": 7.0, "sort": "new"}), ("map", {"search": "bpm>200", "max_stars": 4.0, "status": "ranked"}), ("!map", {"min_stars": 9.0, "max_stars": 2.0}),
    ("mapleaderboard", {"mods": "NC", "sort": "accuracy"}), ("recommend", {}), ("recommend", {"improve": True, "filters": "length<1:00"}), ("recommend", {"mods": "HT"}), ("!recommend", {"filters": "nonsense"}), ("farm", {"mods": "NC", "pp": 200}), ("farm", {"reset": True}), ("farm", {"filters": "stars<7 length<1:30"}), ("!farm", {"filters": "nonsense"}), ("leaderboard", {"country": "de", "rank": 22}),
    ("leaderboard", {"sort": "score"}), ("records", {}), ("countryleaderboard", {}), ("serverleaderboard", {}), ("daily", {}),
    ("track", {"user": "NuzzyBat"}), ("tracklist", {}), ("untrack", {"user": "NuzzyBat"}), ("!verify", {}),
    ("!link", {"username": "Alan1234"}), ("help", {}), ("help", {"command": "top"}), ("ping", {}), ("uptime", {}), ("account", {}), ("dailychannel", {"channel": CHANNEL}), ("dailyrole", {"role": ROLE}), ("dailyoff", {}), ("!dailyoff", {}),
    ("unlink", {}), ("!recent", {}), ("link", {"username": "Alan1234"}), ("!verify", {}),
]


class Sent:
    async def edit(self, **kwargs):
        pass


def check(kwargs):
    """Discord's limits, which the API would refuse a message over"""
    problems = []
    embed = kwargs.get("embed")
    if embed:
        if len(embed) > 6000: problems.append(f"embed is {len(embed)} long")
        if len(embed.description or "") > 4096: problems.append("description too long")
        if len(embed.title or "") > 256: problems.append("title too long")
        for f in embed.fields:
            if not f.value or len(f.value) > 1024 or len(f.name) > 256: problems.append(f"bad field {f.name}")
        text = str(embed.to_dict())
        for bad in ("None", "nan"):
            if f" {bad} " in text or f"**{bad}" in text: problems.append(f"shows {bad}")
    if kwargs.get("file"):
        size = kwargs["file"].fp.seek(0, 2)
        if not 1000 < size < 8_000_000: problems.append(f"file is {size} bytes")
    if kwargs.get("view"):
        for row in kwargs["view"].to_components():
            for item in row["components"]:
                if len(item.get("options", [])) > 25: problems.append("too many options")
    return problems


def describe(args, kwargs):
    embed = kwargs.get("embed")
    if not embed:
        file = kwargs.get("file")
        return f"[image] {file.description}" if file else str(args[0] if args else kwargs.get("content"))
    parts = [embed.author and embed.author.name, embed.title, embed.description]
    parts += [f"[{f.name}] {f.value}" for f in embed.fields] + [embed.footer and embed.footer.text]
    return "\n".join(p for p in parts if p)


async def background_jobs(bot, broken, people):
    """The daily map and tracking loops, each run twice: the second time must stay quiet"""
    posts = []
    async def send(self, **kwargs):
        posts.append((self.id, kwargs))
    discord.TextChannel.send = send

    def expect(name, count):
        if len(posts) != count:
            broken.append(f"{name}: {len(posts)} posts instead of {count}")
        for _, kwargs in posts:
            broken.extend(f"{name}: {p}" for p in check(kwargs))
            if SHOW:
                print(f"\n===== {name}\n{kwargs.get('content')}\n{describe((), kwargs)}")
        posts.clear()

    daily = bot.get_cog("Admin").post_daily
    db.execute("INSERT INTO daily_config VALUES (?, ?, ?, ?)", GUILD, CHANNEL, ROLE, "2026-01-01")
    db.execute("INSERT INTO daily_config VALUES (?, ?, ?, ?)", GUILD + 1, 999, None, None)  # a deleted channel
    await daily()
    expect("daily", 1)
    await daily()
    expect("daily again", 0)

    profile = await api.profile(people[0]["userId"])
    newest = sorted((p["at"] for p in profile["topPlays"]), reverse=True)
    db.execute("INSERT INTO trackers VALUES (?, ?, ?, ?, ?, ?)", CHANNEL, people[0]["userId"], GUILD, "old name", 100, newest[2])
    tracking = bot.get_cog("Tracking").check
    await tracking()
    expect("tracking", 2)
    await tracking()
    expect("tracking again", 0)


async def map_menus(broken):
    from cogs.maps import MapView, draw_map, hardest
    maps = (await api.search_maps(status="ranked", sortBy="playCount", limit=25))["maps"]
    view = MapView(ME, CHANNEL, maps, maps[0], hardest(maps[0]))
    broken.extend(f"map menu: {p}" for p in check({"view": view}))
    async def one(m):
        view._pick_map(m["mapsetId"])
        view._pick_difficulty(m["difficulties"][0]["id"])
        view.remember()
        view._build()
        broken.extend(f"map menu {m['songName']}: {p}" for p in check({"view": view, **(await draw_map(m, m["difficulties"][0])).message()}))
    for m in maps[:8]:
        await one(m)


async def main():
    db.init_db(":memory:")
    # Finding the real farm maps takes minutes, so the most played ones stand in for them
    ranked = sorted(await api.ranked_maps(), key=lambda m: -m["playCount"])[:120]
    charts = {(m["mapsetId"], d["name"], speed): (9, 1.0) for m in ranked for d in m["difficulties"] for speed in farm.SPEEDS}
    db.set_farm_study(charts, [(str(i), list(charts)[i::7]) for i in range(7)])
    bot = create_bot()
    state = bot._connection
    user = {"id": str(ME), "username": "tester", "discriminator": "0", "avatar": None}
    state.user = discord.ClientUser(state=state, data={**user, "id": "42", "bot": True})
    member = {"user": user, "roles": [], "joined_at": "2026-01-01T00:00:00+00:00", "deaf": False, "mute": False, "flags": 0}
    role = {"id": str(ROLE), "name": "daily", "permissions": str(discord.Permissions.all().value), "position": 0,
            "color": 0, "colors": {"primary_color": 0}, "hoist": False, "managed": False, "mentionable": False, "flags": 0}
    guild = discord.Guild(state=state, data={
        "id": str(GUILD), "name": "Test", "owner_id": str(ME), "roles": [{**role, "id": str(GUILD)}, role],
        "channels": [{"id": str(CHANNEL + i), "type": 0, "name": "general", "position": 0, "permission_overwrites": []}
                     for i in range(len(PREFIX) + len(SLASH) + 1)],
        "members": [member, {**member, "user": {**user, "id": "42"}}], "emojis": [], "stickers": [], "features": [],
        "member_count": 2, "verification_level": 0, "premium_tier": 0, "preferred_locale": "en-US", "nsfw_level": 0,
        "mfa_level": 0, "default_message_notifications": 0, "explicit_content_filter": 0, "system_channel_flags": 0,
        "afk_timeout": 0})
    state._add_guild(guild)

    people = await api.players()
    db.set_link(ME, people[0]["userId"], people[0]["username"])
    db.set_link(OTHER, people[4]["userId"], people[4]["username"])
    db.remember_member(GUILD, OTHER)

    # A context variable, because py-cord handles errors in a task of their own
    replies = contextvars.ContextVar("replies")
    async def respond(self, *args, **kwargs):
        replies.get().append((args, kwargs))
        return Sent()
    async def defer(self, *args, **kwargs):
        pass
    for cls in (bridge.BridgeExtContext, bridge.BridgeApplicationContext):
        cls._respond, cls._defer = respond, defer
    checks._COMMANDS = 10 ** 6
    bot.ws = type("Socket", (), {"latency": 0.05})()

    broken = []
    from utils import logger
    real_exception = logger.exception
    def record(message, err):
        broken.append(f"{message}: {type(err).__name__}: {err}")
        real_exception(message, err)
    import main as main_module
    main_module.exception = record

    async def report(name, refused, silent=False):
        got = replies.get()
        for _ in range(200):  # errors are answered a moment later
            if got or silent:
                break
            await asyncio.sleep(0.01)
        problems = [p for _, kwargs in got for p in check(kwargs)]
        if len(got) != (0 if silent else 1):
            problems.append(f"{len(got)} replies")
        failed = any(k.get("embed") and k["embed"].colour and k["embed"].colour.value == 0xEF4444 for _, k in got)
        if failed != refused:
            problems.append("should have been refused" if refused else describe(*got[0]))
        broken.extend(f"{name}: {p}" for p in problems)
        for _, kwargs in got:
            if SAVE and kwargs.get("file"):
                path = Path(SAVE) / (re.sub(r"\W+", "_", name).strip("_")[:60] + ("_slash" if name[0] == "/" else "") + ".png")
                path.write_bytes(kwargs["file"].fp.getvalue())
        if SHOW:
            print(f"\n===== {name}")
            for args, kwargs in got:
                print(describe(args, kwargs))
        return got

    async def turn_pages(name, got):
        """Presses through a paged reply: the second and the last page"""
        for _, kwargs in got:
            view = kwargs.get("view")
            if hasattr(view, "make_page"):
                for index in {1, min(view.count, 50) - 1}:
                    try:
                        page = await view.make_page(index)
                        sent = page.message() if isinstance(page, Card) else {"embed": page}
                        view._update(page)
                        broken.extend(f"{name} page {index}: {p}" for p in check({**sent, "view": view}))
                    except Exception as e:
                        # Small countries really do have fewer pages
                        if not (isinstance(e, UserError) and "Nobody from" in str(e)):
                            broken.append(f"{name} page {index}: {type(e).__name__}: {e}")

    async def prefix(text, channel_id=CHANNEL):
        refused, text = text.startswith("!"), text.lstrip("!")
        replies.set([])
        channel = guild.get_channel(channel_id)
        message = discord.Message(state=state, channel=channel, data={
            "id": "5", "channel_id": str(channel_id), "guild_id": str(GUILD), "author": user, "member": member,
            "content": config.PREFIX + text, "timestamp": "2026-01-01T00:00:00+00:00", "edited_timestamp": None,
            "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [],
            "embeds": [], "pinned": False, "type": 0})
        await bot.process_commands(message)
        name = config.PREFIX + text
        await turn_pages(name, await report(name, refused, text == "notacommand"))

    commands = {c.name: c for c in bot.pending_application_commands}
    for i, c in enumerate(commands.values(), 1):
        c.id = 7000 + i
        bot._application_commands[str(c.id)] = c
    kinds = {str: 3, int: 4, bool: 5, float: 10}

    async def slash(command, options, channel_id=CHANNEL):
        refused, command = command.startswith("!"), command.lstrip("!")
        replies.set([])
        interaction = discord.Interaction(state=state, data={
            "id": "6", "application_id": "42", "type": 2, "token": "x", "version": 1, "guild_id": str(GUILD),
            "channel_id": str(channel_id), "channel": {"id": str(channel_id), "type": 0, "name": "general"},
            "member": {**member, "permissions": str(discord.Permissions.all().value)}, "entitlements": [],
            "authorizing_integration_owners": {}, "attachment_size_limit": 1000, "locale": "en-US",
            "data": {"id": str(commands[command].id), "name": command, "type": 1, "options": [
                {"name": k, "type": {"channel": 7, "role": 8}.get(k) or kinds[type(v)],
                 "value": str(v) if k in ("channel", "role") else v} for k, v in options.items()],
                "resolved": {"roles": {str(ROLE): role}, "channels": {str(CHANNEL): {
                    "id": str(CHANNEL), "type": 0, "name": "general", "permissions": str(discord.Permissions.all().value)}}}}})
        await bot.process_application_commands(interaction)
        name = f"/{command} {options or ''}"
        await turn_pages(name, await report(name, refused))

    async def run(jobs):
        # Four at a time is quick without leaning on the game's server
        gate = asyncio.Semaphore(4)
        async def one(name, job):
            async with gate:
                try:
                    await job
                except Exception as e:
                    broken.append(f"{name} raised {type(e).__name__}: {e}")
        await asyncio.gather(*(one(n, j) for n, j in jobs))

    # These change the state they share, so they run in order afterwards
    ordered = {"track", "tracked", "tracklist", "untrack", "stopdaily", "setdaily", "dailychannel", "dailyrole", "dailyoff",
               "link", "unlink", "verify", "status", "account"}
    calls = [(t, t.split()[0], prefix, (t,)) for t in PREFIX] + [(c, c, slash, (c, o)) for c, o in SLASH]
    after_unlink = False
    loose, later = [], []
    for i, (name, command, call, args) in enumerate(calls):
        channel_id = CHANNEL + i + 1  # one each, since a channel remembers its last map
        db.set_channel_map(channel_id, MAP, "F#ck You!")
        in_order = command.lstrip("!") in ordered or after_unlink
        after_unlink |= command == "unlink"
        if in_order:
            later.append((name, call, args))
        else:
            loose.append((name, call(*args, channel_id)))
    await run(loose)
    for name, call, args in later:
        await run([(name, call(*args))])

    await background_jobs(bot, broken, people)
    await map_menus(broken)
    await api.close_api()
    db.close_db()
    print(f"\n{len(PREFIX)} prefix and {len(SLASH)} slash calls, {len(broken)} problems")
    print("\n".join(broken))
    return bool(broken)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
