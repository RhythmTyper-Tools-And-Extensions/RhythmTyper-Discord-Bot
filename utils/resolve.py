from utils import api, db
from utils.args import MENTION, USER_LINK
from utils.errors import ApiError, UserError


async def find_player(name):
    """(user_id, username) for a RhythmTyper username, in any casing"""
    wanted = name.lower()
    try:
        # Free once cached, and searching costs from the small hourly budget
        for player in await api.players():
            if player["username"].lower() == wanted:
                return player["userId"], player["username"]
    except ApiError:
        pass
    found = await api.search_users(name) if len(name) >= 2 else []
    if not found:
        raise UserError(f"There's no RhythmTyper player called `{name[:32]}`.")
    exact = next((u for u in found if u["username"].lower() == wanted), None)
    best = exact or max(found, key=lambda u: u["totalPP"])
    return best["userId"], best["username"]


async def resolve_player(ctx, target=None):
    """The user id for a username, @mention or profile link, or for whoever is asking"""
    mention = MENTION.match(target) if target else None
    if target and not mention:
        link = USER_LINK.search(target)
        return link.group(1) if link else (await find_player(target.lstrip("@")))[0]

    discord_id = int(mention.group(1)) if mention else ctx.author.id
    link = db.get_link(discord_id)
    if link:
        return link["user_id"]
    if discord_id == ctx.author.id:
        raise UserError("You haven't linked your account yet. Use `/link`, or add a RhythmTyper username.")
    raise UserError(f"<@{discord_id}> hasn't linked a RhythmTyper account.")


async def player_autocomplete(ctx):
    """Username suggestions, best players first"""
    typed = (ctx.value or "").lower()
    try:
        names = [p["username"] for p in await api.players()]
    except ApiError:
        return []
    starts = [n for n in names if n.lower().startswith(typed)]
    inside = [n for n in names if typed in n.lower()[1:]] if len(starts) < 25 else []
    return list(dict.fromkeys(starts + inside))[:25]
