# RhythmTyper Discord Bot

Discord bot integration for **RhythmTyper**, a rhythm-based typing game. Built with **py-cord** and **SQLite**.

This repository is intended for **developers** who want to extend, contribute to, or build on top of the bot.

---

## 🎮 Commands

Everything works as `/command` or `>command`, and `>help map` explains one command with examples. Leave the player out to see yourself, or give a username, an @mention or a profile link.

| Command | Short | What it does |
|---|---|---|
| `link` `verify` `unlink` `account` | | Connect a RhythmTyper account with a code in your profile description |
| `profile` | `>u` | Rank graph, peak rank, last 7 days, grades and best plays |
| `recent` | `>rs` | Latest plays, with the pp an FC would have given |
| `top` | `>t` | Best plays, filtered and sorted: `>top alan +NC stars=9 -s acc` |
| | `>rb` | Newest top plays |
| `scores` | `>c` | All your scores on the last map in the channel |
| `compare` | `>compare relikOS NuzzyBat` | Any two players' stats and scores side by side. With one name, it's them and you |
| `firsts` `snipes` | | #1 scores held, and first places taken and lost |
| `whatif` | `>wi 200` | What a new play would do to pp and rank |
| `pp` | `>pp 3000` | The play needed to reach a pp total |
| `map` | `>m kizuna`, `>m stars>6 bpm>180 length<1:30` | Search that forgives typos, with stars, mods and exact pp for 95% to 100%. Filters: `stars`, `bpm`, `length`, `od`, `keys`, `status`, `sort` |
| `mapleaderboard` | `>mlb +NC` | A map's leaderboard |
| `farm` | `>farm 150 +NC length<1:30` | Farm maps, the ones that raise your total pp the most first, new ones each time (`>farm reset` starts over), for a mod, a pp amount or `map` filters |
| `recommend` | `>rec +NM length<1:30` | Ranked maps you haven't played that players with similar top plays have. `>rec improve` shows played ones where you could beat your pp |
| `daily` | | Today's map |
| `leaderboard` | `>lb US 50` | Global or country rankings |
| `serverleaderboard` | `>slb` | Linked players in this server |
| `records` `countryleaderboard` | `>tp` `>clb` | Highest pp plays, and countries by pp |
| `track` `untrack` `tracklist` | | Post a player's new top plays in a channel (Manage Server) |
| `dailychannel` `dailyrole` `dailyoff` | | Daily map channel and role (Administrator) |

Filters for `>` commands: `+NC` mods (`+NM` for none), `-s` sort, `-i` or a small number for the position, `-d "difficulty"`.

---

## ⚙️ Setup

You need Python 3.11+ and a [Discord bot token](https://discord.com/developers/applications) with the **Message Content** intent turned on. There's no database to set up.

```bash
git clone https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot.git
cd RhythmTyper-Discord-Bot
python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Make a `.env` file with your token, then run `python main.py`:

```env
TOKEN=your_discord_bot_token
```

Optional settings:

| Variable | Default | |
|---|---|---|
| `DB_PATH` | `data/bot.db` | Where the data is kept. **On a host, point this at a disk that survives restarts.** |
| `DAILY_HOUR_UTC` | `12` | When the daily map is posted |
| `PREFIX` | `>` | |
| `ENV_FILE` | `.env` | Another settings file, e.g. `main.env`. Set it in the shell, not in `.env`. |

### Moving from the old Postgres/Supabase version

With the old `PG_*` values still in your env file:

```bash
pip install asyncpg
python tools/import_postgres.py .env
```

It only reads from Postgres, and it's safe to run twice.

---

## 🧭 How it works

- `cogs/` holds the commands. The slash and `>` versions of a command both call one shared method.
- `utils/api.py` is the only place that talks to RhythmTyper. The game is [open source](https://github.com/andrewli336/RhythmTyper), and its routes are in `functions/src/routes`. Some of them share a budget of **1000 requests an hour**, so everything is cached.
- `utils/pp.py` works out pp from existing scores. It copies version `10.0.0` of the game's formula. If the game changes its formula, FC and per-accuracy pp hide themselves until this file is updated.
- `utils/upkeep.py` checks every hour whether the game changed its pp or star formula, reads the new numbers, and uses them once they match real scores. Once a day it also checks the API answers the commands need. It messages the bot's owner when something changed or broke. If the formula works in a new way, `_PP_END` and `_STAR_END` there are what to update.
- `utils/farm.py` decides what a farm map is, from the top plays of 300 players, and which ones suit somebody, from the players most like them. That takes about 5 to 10 minutes after the first start and is redone every day.
- `utils/list_card.py` is the picture every list answers with. A new list only has to fill in its rows.
- `utils/canvas.py` draws the image cards, with the game's own font and colours. The fonts are in `assets/fonts`, so cards look the same on every machine.
- `utils/db.py` is the SQLite storage. Back up `data/bot.db` and you've backed up everything.

### Tests

```bash
python -m unittest                 # offline
python -m tests.live_smoke show    # every command against the real API, without logging in to Discord
```

---

## 🤝 Contributing

We welcome contributions from developers of all skill levels! Whether you're fixing a bug, adding a feature, or improving documentation, your help is appreciated.

### For First-Time Contributors

Never made a Discord bot before? No problem! Here's what you need to know:

- **Discord Bots 101**: Bots respond to commands and events in Discord servers
- **py-cord**: The library we use to interact with Discord's API ([Documentation](https://docs.pycord.dev/))
- **Async/Await**: Python's way of handling concurrent operations (used heavily in Discord bots)
- **SQLite**: A database in a single file, built into Python

**Helpful Resources**:
- [py-cord Getting Started](https://docs.pycord.dev/en/stable/index.html)
- [Discord Developer Portal](https://discord.com/developers/docs/intro)
- [RhythmTyper's source](https://github.com/andrewli336/RhythmTyper)

**Need Help?** Join the [RhythmTyper Bot Development Server](https://discord.gg/Kc6nJWJG8v) to ask questions and get guidance from other contributors!

### How to Contribute

1. **Fork the repository**
   
   Click the "Fork" button at the top right of this page to create your own copy.

2. **Clone your fork**
   ```bash
   git clone https://github.com/YOUR_USERNAME/RhythmTyper-Discord-Bot.git
   cd RhythmTyper-Discord-Bot
   ```

3. **Create a new branch**
   ```bash
   git checkout -b feature/my-awesome-feature
   ```
   
   Use a descriptive name:
   - `feature/add-stats-command` for new features
   - `fix/leaderboard-crash` for bug fixes
   - `docs/update-readme` for documentation

4. **Make your changes**
   - Keep code clean and modular
   - Add comments to explain complex logic
   - Follow existing code style and conventions
   - Test your changes thoroughly

5. **Test locally**
   
   Make sure the bot runs without errors:
   ```bash
   python main.py
   ```
   
   Test your new feature/fix in a Discord server.

6. **Commit your changes**
   ```bash
   git add .
   git commit -m "Add feature: description of what you did"
   ```
   
   Write clear commit messages:
   - ✅ "Add /profile command to display user stats"
   - ❌ "updated stuff"

7. **Push to your fork**
   ```bash
   git push origin feature/my-awesome-feature
   ```

8. **Open a Pull Request**
   - Go to the original repository on GitHub
   - Click "Pull Requests" → "New Pull Request"
   - Select your fork and branch
   - Fill out the PR template:
     - **What does this PR do?**
     - **Why is this change needed?**
     - **How did you test it?**
     - **Screenshots** (if applicable)
   - Submit and wait for review!

### Code Review Process

- A maintainer will review your PR within a few days
- They may request changes or ask questions
- Make requested changes by pushing new commits to your branch
- Once approved, your PR will be merged! 🎉

### What to Contribute

Not sure where to start? Check out:
- [Good First Issues](https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot/labels/good%20first%20issue)
- [Help Wanted](https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot/labels/help%20wanted)

**Ideas for contributions**:
- A pp calculator for any accuracy, misses and mods
- Score cards drawn as images
- Tracking a mapper's new maps, or a map's new #1
- A "guess the background" or "higher or lower" game

---

## 📝 Code Style Guidelines

- Use **4 spaces** for indentation
- Follow [PEP 8](https://pep8.org/) Python style guide
- Use **type hints** where possible
- Write **docstrings** for functions and classes
- Keep functions focused and single-purpose
- Use **async/await** for I/O operations

Example:
```python
def get_link(discord_id):
    """The RhythmTyper account linked to a Discord user, or None"""
    return fetchrow("SELECT user_id, username FROM links WHERE discord_id = ?", discord_id)
```

---

## 🐛 Reporting Issues

Found a bug? Please [open an issue](https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot/issues/new) with:
- Clear description of the problem
- Steps to reproduce
- Expected vs actual behavior
- Screenshots/error logs (if applicable)
- Your environment (Python version, OS, etc.)

---

## 📜 License

This project is licensed under the [MIT License](LICENSE) - see the LICENSE file for details.

---

## 🙏 Acknowledgments

- RhythmTyper game developers
- py-cord community
- All contributors who help improve this bot

---

## 💬 Support

Need help? Have questions?
- Join the [RhythmTyper Bot Development Server](https://discord.gg/c4x4NefeTW) - for bot development discussions
- Join the [RhythmTyper Discord Server](https://discord.gg/Kc6nJWJG8v) - for the game community
- Open an [issue](https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot/issues)
- Check existing [discussions](https://github.com/RhythmTyper-Tools-And-Extensions/RhythmTyper-Discord-Bot/discussions)

---

**Happy coding! 🚀**
