import math
from dataclasses import dataclass, field
from io import BytesIO

import discord

from utils.errors import UserError
from utils.fmt import error_embed
from utils.logger import exception


@dataclass
class Card:
    """A drawn answer. Pages can be these as well as embeds."""
    image: BytesIO
    name: str
    description: str  # for screen readers
    links: list = field(default_factory=list)  # [(label, url)]
    content: str = None

    def message(self):
        # A copy, since one card can go to several channels
        parts = {"file": discord.File(BytesIO(self.image.getvalue()), self.name, description=self.description[:1000])}
        return {**parts, "content": self.content} if self.content else parts

    def add_links(self, view):
        for i, (label, url) in enumerate(self.links):
            view.add_item(discord.ui.Button(label=label, url=url, row=1 + i // 5))


async def send_card(ctx, card):
    view = discord.ui.View()
    card.add_links(view)
    await ctx.respond(**card.message(), view=view)


async def post_card(channel, card, content, **kwargs):
    """Sends a card nobody asked for, as text where the bot isn't allowed to attach pictures"""
    if channel.permissions_for(channel.guild.me).attach_files:
        view = discord.ui.View()
        card.add_links(view)
        await channel.send(**{**card.message(), "content": content}, view=view, **kwargs)
    else:
        links = " • ".join(f"[{label}](<{url}>)" for label, url in card.links)
        await channel.send(content=f"{content}\n{discord.utils.escape_markdown(card.description[:1200])}\n{links}", **kwargs)


class OwnedView(discord.ui.View):
    """Buttons only the person who ran the command can press. They switch off when unused."""

    def __init__(self, owner_id, timeout=180):
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        self.sent = None

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("Run the command yourself to use its buttons.", ephemeral=True)
        return False

    async def on_error(self, error, item, interaction):
        if isinstance(error, UserError):
            message = str(error)
        else:
            exception("Button failed", error)
            message = "Something broke on my side, sorry."
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(embed=error_embed(message), ephemeral=True)

    async def on_timeout(self):
        for item in self.children:
            if getattr(item, "url", None) is None:
                item.disabled = True
        if self.sent:
            try:
                await self.sent.edit(view=self)
            except discord.HTTPException:
                pass  # the message is gone or too old to edit


class Pages(OwnedView):
    """Previous and next buttons around `make_page(index) -> Embed or Card`, which can be async work"""

    def __init__(self, owner_id, make_page, count, index=0, page=None):
        super().__init__(owner_id)
        self.make_page, self.count, self.index = make_page, count, index
        self._update(page)

    def _update(self, page=None):
        if isinstance(page, Card):
            for item in [i for i in self.children if getattr(i, "url", None)]:
                self.remove_item(item)
            page.add_links(self)
        self.first.disabled = self.previous.disabled = self.index <= 0
        self.next.disabled = self.last.disabled = self.index >= self.count - 1
        self.position.label = f"{self.index + 1}/{self.count}"

    async def _go(self, interaction, index):
        await interaction.response.defer()
        page = await self.make_page(index)
        self.index = index
        self._update(page)
        if isinstance(page, Card):
            # attachments=[] takes the old picture off
            await interaction.edit_original_response(**page.message(), attachments=[], view=self)
        else:
            await interaction.edit_original_response(embed=page, view=self)

    @discord.ui.button(label="«")
    async def first(self, button, interaction):
        await self._go(interaction, 0)

    @discord.ui.button(label="‹", style=discord.ButtonStyle.primary)
    async def previous(self, button, interaction):
        await self._go(interaction, max(self.index - 1, 0))

    @discord.ui.button(label="1/1", disabled=True)
    async def position(self, button, interaction):
        pass

    @discord.ui.button(label="›", style=discord.ButtonStyle.primary)
    async def next(self, button, interaction):
        await self._go(interaction, min(self.index + 1, self.count - 1))

    @discord.ui.button(label="»")
    async def last(self, button, interaction):
        await self._go(interaction, self.count - 1)


async def send_pages(ctx, make_page, count, index=0):
    if not 0 <= index < count:
        raise UserError(f"There {'is' if count == 1 else 'are'} only {count} of those.")
    page = await make_page(index)
    drawn = isinstance(page, Card)
    if count == 1:
        return await (send_card(ctx, page) if drawn else ctx.respond(embed=page))
    view = Pages(ctx.author.id, make_page, count, index, page)
    view.sent = await ctx.respond(**(page.message() if drawn else {"embed": page}), view=view)


async def send_list(ctx, items, make_page, per_page=5):
    """Pages over a list we already have. make_page(items on the page, index of the first)"""
    async def page(index):
        start = index * per_page
        return await make_page(items[start:start + per_page], start)
    await send_pages(ctx, page, math.ceil(len(items) / per_page))
