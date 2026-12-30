import time
from collections import defaultdict, deque

from utils.errors import UserError

_COMMANDS, _SECONDS = 6, 12
_recent = defaultdict(deque)


async def begin(ctx, ephemeral=False):
    """Starts a command that talks to the API: shows the bot as busy and stops spam"""
    now, used = time.monotonic(), _recent[ctx.author.id]
    while used and now - used[0] > _SECONDS:
        used.popleft()
    if len(used) >= _COMMANDS:
        raise UserError(f"Slow down a little, try again in {int(_SECONDS - (now - used[0])) + 1}s.")
    used.append(now)
    await ctx.defer(ephemeral=ephemeral)


def require_permission(ctx, name):
    if not ctx.guild:
        raise UserError("That only works in a server.")
    if not getattr(ctx.author.guild_permissions, name):
        raise UserError(f"You need the **{name.replace('_', ' ').title()}** permission for that.")
