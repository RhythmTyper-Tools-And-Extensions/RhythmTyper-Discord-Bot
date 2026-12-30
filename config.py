import os, time
from pathlib import Path

import dotenv

ROOT = Path(__file__).resolve().parent

# ENV_FILE picks another bot's settings, e.g. ENV_FILE=main.env
dotenv.load_dotenv(ROOT / os.getenv("ENV_FILE", ".env"))

start_time = time.time()

PREFIX = os.getenv("PREFIX", ">")
API_URL = os.getenv("API_URL", "https://api.rhythmtyper.net").rstrip("/")
SITE_URL = "https://rhythmtyper.net"

# Must be on a disk that survives restarts
DB_PATH = Path(os.getenv("DB_PATH") or ROOT / "data" / "bot.db")

# When the daily map goes out
DAILY_HOUR_UTC = int(os.getenv("DAILY_HOUR_UTC", "12"))

TRACK_INTERVAL_MINUTES = 5
UPKEEP_MINUTES = 60  # how often it looks for a new pp formula
MAX_TRACKED_PER_GUILD = 20

grade_emojis = {
    "D": "<:D_:1458066183382368448>",
    "C": "<:C_:1458066166328328277>",
    "B": "<:B_:1458066143435554902>",
    "A": "<:A_:1458066125358370999>",
    "S": "<:S_:1458066106966347928>",
    "SS": "<:SS_:1458066072971382955>"
}

# The game's own status colours
status_colors = {
    "ranked": 0x4ADE80,
    "qualified": 0x38BDF8,
    "loved": 0xFF66AB,
    "custom": 0xB5A482,
    "unranked": 0x888888,
}
ACCENT = 0x8B5CF6
