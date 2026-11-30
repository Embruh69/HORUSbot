"""
Lancer TTRPG Discord Bot
Main entry point — loads config from .env, connects to Discord.

Every command is available two ways:
  • prefix — !hp, !npc list …   (COMMAND_PREFIX, default "!")
  • slash  — /hp, /npc list …   (cogs/slash.py)
"""
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

# Load .env before anything else
load_dotenv()

# ── Config from environment ───────────────────────────────────────────────────

DISCORD_TOKEN  = os.getenv("DISCORD_TOKEN")
COMMAND_PREFIX = os.getenv("COMMAND_PREFIX", "!")

# Optional. When set, slash commands are synced to this one server only, which
# updates instantly — handy while developing. Leave it unset in production to
# sync globally (can take a while to appear in servers).
DEV_GUILD_ID = os.getenv("DEV_GUILD_ID")

if not DISCORD_TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN is not set.\n"
        "Copy .env.example to .env and fill in your bot token.\n"
        "Get one at https://discord.com/developers/applications"
    )

# ── Bot setup ─────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.message_content = True   # required for prefix commands

# help_command=None: cogs/help.py provides its own !help and /help.
bot = commands.Bot(command_prefix=COMMAND_PREFIX, intents=intents, help_command=None)

# Order matters: cogs.slash uses the Character / Encounter cogs at runtime.
EXTENSIONS = (
    "cogs.character",
    "cogs.use",
    "cogs.encounter",
    "cogs.help",
    "cogs.slash",
)


@bot.event
async def on_ready():
    print(f" Logged in as {bot.user}  (id: {bot.user.id})")
    print(f"    Prefix : {COMMAND_PREFIX}")
    print(f"    Guilds : {len(bot.guilds)}")


@bot.event
async def setup_hook():
    for ext in EXTENSIONS:
        await bot.load_extension(ext)

    # Publish slash commands once at startup (not in on_ready, which fires
    # again on every gateway reconnect).
    if DEV_GUILD_ID:
        guild = discord.Object(id=int(DEV_GUILD_ID))
        bot.tree.copy_global_to(guild=guild)
        synced = await bot.tree.sync(guild=guild)
        print(f"    Slash  : synced {len(synced)} commands to guild {DEV_GUILD_ID}")
    else:
        synced = await bot.tree.sync()
        print(f"    Slash  : synced {len(synced)} commands globally")


# ── Run ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    bot.run(DISCORD_TOKEN, log_handler=None)  # discord.py sets up logging itself
