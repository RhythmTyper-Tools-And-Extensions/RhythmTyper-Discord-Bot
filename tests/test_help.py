import unittest

from cogs import help as helps
from main import create_bot


class HelpPages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = create_bot()

    async def test_every_command_is_listed_once(self):
        listed = [name for _, entries in helps.CATEGORIES.values() for name in entries]
        self.assertEqual(sorted(listed), sorted(c.name for c in self.bot.pending_application_commands))

    async def test_short_names_and_examples_run_the_right_command(self):
        for name, entry in helps.ENTRIES.items():
            for typed in filter(None, [entry.short, *(typed for typed, _ in entry.examples)]):
                command = self.bot.get_command(typed.split()[0])
                self.assertIsNotNone(command, typed)
                self.assertIn(command.name, (name, "recentbest"), typed)

    async def test_pages_fit_in_discord(self):
        for command in self.bot.pending_application_commands:
            command.id = 10 ** 18
        pages = [helps.home_embed(self.bot), *(helps.category_embed(self.bot, t) for t in helps.CATEGORIES),
                 *(helps.command_embed(self.bot, n) for n in helps.ENTRIES)]
        for page in pages:
            self.assertLess(len(page), 6000)
            self.assertLessEqual(len(page.description), 4096)
            for field in page.fields:
                self.assertLessEqual(len(field.value), 1024)
        for title in ("Start", None, *helps.CATEGORIES):
            helps.HelpView(1, self.bot, title).to_components()


if __name__ == "__main__":
    unittest.main()
