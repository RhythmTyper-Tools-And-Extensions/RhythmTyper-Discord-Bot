from dataclasses import dataclass

import discord
from discord.ext import commands

import config
from utils.errors import UserError
from utils.views import OwnedView

P = config.PREFIX
AIM = "`94.2% FC` is the accuracy to aim for with a full combo. With misses you need about 1 to 2% more"
MODS = "`+NC` only plays with those mods, `+NM` for none"
PLAYER = "Add a username or @mention to see someone else"


@dataclass
class Entry:
    text: str
    short: str = ""  # the quickest way to type it
    examples: tuple = ()  # (what to type after the prefix, what that does)
    notes: tuple = ()


# Every command is in here once, which tests/test_help.py checks
CATEGORIES = {
    "Scores": ("🎯", {
        "recent": Entry("Your latest play", "rs", (
            ("rs", "your latest play"), ("rs NuzzyBat", "someone else's"), ("rs 3", "the third latest"), ("rs +NC", "the latest with NC")),
            (PLAYER, MODS)),
        "top": Entry("Your best plays", "t", (
            ("top", "your top 100"), ("top 5", "only your #5 play"), ("top +NC -s acc", "NC plays, best accuracy first"),
            ("top stars=9", "only your 9★ plays"), ("top length<1:00 bpm>200", "short and fast ones"),
            ("rb", "your newest top plays")), (PLAYER, MODS, "Filters: `stars`, `bpm`, `length`, `od`, `keys`, counted with the play's mods",
                                               "`-s` sorts by `pp`, `acc`, `date`, `score`, `combo` or `misses`")),
        "scores": Entry("Your scores on the last map shown here", "c", (
            ("c", "how you did on the map someone just posted"), ("c NuzzyBat", "how they did")),
            ("Works after any map, score or map link in the channel",)),
        "compare": Entry("Two players side by side", "pc", (
            ("compare NuzzyBat", "you and NuzzyBat"), ("compare relikOS NuzzyBat", "those two"))),
        "firsts": Entry("Every map a player is #1 on", "", (("firsts", "yours"), ("firsts NuzzyBat", "theirs"))),
        "snipes": Entry("First places taken and lost lately", "", (("snipes", "yours"), ("snipes NuzzyBat", "theirs"))),
    }),
    "Players": ("👤", {
        "profile": Entry("Rank graph, stats, grades and best plays", "u", (("u", "you"), ("u NuzzyBat", "someone else"))),
        "whatif": Entry("What a new play would do to your pp", "wi", (
            ("wi 200", "if you got a 200pp play"), ("wi 200 NuzzyBat", "if they did"))),
        "pp": Entry("The play you need to reach a pp total", "", (("pp 3000", "what gets you to 3,000pp"), ("pp 3000 NuzzyBat", "for them"))),
        "farm": Entry("Farm maps that would raise your pp the most", "f", (
            ("farm", "with the mods you already play"), ("farm +NC", "played with NC or DT"), ("farm 150 +NC", "worth about 150pp for you"),
            ("farm +HT length<1:30", "short ones with HT"), ("farm NuzzyBat", "for someone else"),
            ("farm reset", "start from the best ones again")),
            ("Filters: `stars`, `bpm`, `length`, `od`, `keys`, counted with the mod on",
             "The ones that raise your total the most come first, and it shows new maps each time",
             "Farm maps are the ones far more players have in their top plays than other maps with those stars",
             "The pp is a guess from how you do on maps with similar stars", AIM)),
        "recommend": Entry("New ranked maps that players like you have", "rec", (
            ("rec", "maps you haven't played"), ("rec improve", "maps you've played where you could beat your pp"),
            ("rec +NM length<1:30", "short ones with no mod"), ("rec improve +NC stars<7", "both together"), ("rec NuzzyBat", "for someone else")),
            ("Filters: `stars`, `bpm`, `length`, `od`, `keys`, counted with the mod on",
             "With fewer than 5 new ones left, it adds maps to improve on", AIM)),
    }),
    "Maps": ("🎵", {
        "map": Entry("Search maps, with stars and pp", "m", (
            ("m kizuna", "search by name, artist, mapper or tag"), ("m stars>6 bpm>180", "fast 6★ maps"),
            ("m length<1:30 status=ranked sort=new", "new short ranked maps"), ("m", "the last map shown here")),
            ("Filters: `stars`, `bpm`, `length`, `od`, `keys`, `status`, `sort`", "Typos are fine")),
        "mapleaderboard": Entry("The leaderboard of the last map shown here", "mlb", (
            ("mlb", "all mods"), ("mlb +NC -s pp", "NC scores by pp"), ("mlb Hard", "the Hard difficulty")),
            (MODS, "`-s` sorts by `score`, `pp`, `accuracy` or `misses`")),
        "daily": Entry("Today's map", "", (("daily", "the same one for everybody"),)),
    }),
    "Leaderboards": ("🏆", {
        "leaderboard": Entry("The best players", "lb", (
            ("lb", "worldwide"), ("lb US", "one country"), ("lb score", "by ranked score"), ("lb 50", "from #50"))),
        "serverleaderboard": Entry("Linked players in this server", "slb", (("slb", "ranked by pp"),)),
        "countryleaderboard": Entry("Countries by pp", "clb", (("clb", "all countries"),)),
        "records": Entry("The highest pp plays in the game", "tp", (("tp", "from everybody"),)),
    }),
    "Account": ("🔗", {
        "link": Entry("Connect your RhythmTyper account", "", (("link NuzzyBat", "use your own username"),),
                      ("You get a code to put in your profile description, which proves it's you",)),
        "verify": Entry("Finish linking, once the code is in your profile"),
        "unlink": Entry("Disconnect your account"),
        "account": Entry("See which account you're linked to"),
    }),
    "Server setup": ("⚙️", {
        "track": Entry("Post a player's new top plays in this channel", "", (
            ("track NuzzyBat", "new plays in their top 50"), ("track NuzzyBat -top 20", "only their top 20")), ("Needs **Manage Server**",)),
        "untrack": Entry("Stop posting a player's plays", "", (("untrack NuzzyBat", "in this channel"),), ("Needs **Manage Server**",)),
        "tracklist": Entry("Who's being tracked", "tl"),
        "dailychannel": Entry("Post the daily map in a channel", "", (("dailychannel #maps", "every day from now on"),), ("Needs **Administrator**",)),
        "dailyrole": Entry("Ping a role with the daily map", "", (("dailyrole @Daily", "use your own role"),), ("Needs **Administrator**",)),
        "dailyoff": Entry("Stop the daily map", "", (), ("Needs **Administrator**",)),
    }),
    "Bot": ("🤖", {
        "help": Entry("This page, or one command in detail", "", (("help map", "how `map` works"),)),
        "ping": Entry("Check that the bot is alive"),
        "uptime": Entry("When the bot last started"),
    }),
}
ENTRIES = {name: entry for _, entries in CATEGORIES.values() for name, entry in entries.items()}


def mention(bot, name):
    """The slash command as something to click, once Discord has given it an id"""
    command = discord.utils.get(bot.application_commands, name=name)
    return f"</{name}:{command.id}>" if command and command.id else f"**/{name}**"


def home_embed(bot):
    embed = discord.Embed(title="RhythmTyper bot", colour=config.ACCENT, description=(
        f"**New here?** Connect your account with {mention(bot, 'link')}, then try these:\n"
        f"`{P}rs` your latest play\n`{P}u` your profile\n`{P}m kizuna` find a map\n`{P}c` your scores on the last map shown\n\n"
        f"Pick a category below, or use `{P}help map` to read about one command."))
    for title, (emoji, entries) in CATEGORIES.items():
        embed.add_field(name=f"{emoji} {title}", value=" ".join(mention(bot, name) for name in entries), inline=False)
    return embed


def category_embed(bot, title):
    emoji, entries = CATEGORIES[title]
    lines = []
    for name, entry in entries.items():
        short = f" or `{P}{entry.short}`" if entry.short else ""
        lines.append(f"{mention(bot, name)}{short}\n{entry.text}")
    embed = discord.Embed(title=f"{emoji} {title}", colour=config.ACCENT, description="\n\n".join(lines))
    embed.set_footer(text=f"{P}help and a name shows examples, like {P}help {next(iter(entries))}")
    return embed


def command_embed(bot, name):
    entry = ENTRIES[name]
    embed = discord.Embed(title=f"/{name}", colour=config.ACCENT, description=f"{entry.text}\n{mention(bot, name)}")
    if entry.examples:
        embed.add_field(name="Examples", inline=False, value="\n".join(f"`{P}{typed}` {does}" for typed, does in entry.examples))
    if entry.notes:
        embed.add_field(name="Good to know", inline=False, value="\n".join(entry.notes))
    command = bot.get_command(name)
    if command and command.aliases:
        embed.add_field(name="Also works", inline=False, value=" ".join(f"`{P}{alias}`" for alias in command.aliases))
    return embed


class HelpView(OwnedView):
    def __init__(self, owner_id, bot, page=None):
        super().__init__(owner_id)
        self.bot = bot
        self._build(page)

    def _build(self, page):
        self.clear_items()
        select = discord.ui.Select(placeholder="Pick a category", options=[
            discord.SelectOption(label="Start", emoji="🏠", default=page == "Start"),
            *(discord.SelectOption(label=title, emoji=emoji, default=page == title,
                                   description=", ".join(entries)[:100]) for title, (emoji, entries) in CATEGORIES.items())])

        async def picked(interaction):
            chosen = select.values[0]
            self._build(chosen)
            await interaction.response.edit_message(
                embed=home_embed(self.bot) if chosen == "Start" else category_embed(self.bot, chosen), view=self)
        select.callback = picked
        self.add_item(select)
        self.add_item(discord.ui.Button(label="Play RhythmTyper", url=config.SITE_URL))


async def command_autocomplete(ctx):
    typed = ctx.value.lower()
    return [name for name in ENTRIES if typed in name][:25]


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.slash_command(name="help", description="Everything the bot can do")
    @discord.option("command", str, description="Read about one command", required=False, autocomplete=command_autocomplete)
    async def help_slash(self, ctx, command=None):
        await self._help(ctx, command)

    @commands.command(name="help", aliases=["h", "commands"])
    async def help_prefix(self, ctx, *, text=None):
        await self._help(ctx, text)

    async def _help(self, ctx, wanted):
        if not wanted:
            embed, page = home_embed(self.bot), "Start"
        else:
            wanted = wanted.strip().lstrip(f"/{P}").lower()
            category = next((title for title in CATEGORIES if title.lower() == wanted), None)
            command = self.bot.get_command(wanted)  # knows the short names too
            name = {"recentbest": "top"}.get(command.name, command.name) if command else wanted
            if category:
                embed, page = category_embed(self.bot, category), category
            elif name in ENTRIES:
                embed, page = command_embed(self.bot, name), None
            else:
                raise UserError(f"There's no command called `{wanted[:30].replace('`', '')}`. See them all with `{P}help`.")
        view = HelpView(ctx.author.id, self.bot, page)
        view.sent = await ctx.respond(embed=embed, view=view)


def setup(bot):
    bot.add_cog(Help(bot))
