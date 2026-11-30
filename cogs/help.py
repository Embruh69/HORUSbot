"""
Help cog — one hybrid command that works as both ``!help [topic]`` and
``/help [topic]``.

bot.py must create the Bot with ``help_command=None`` so discord.py's built-in
help doesn't collide with this one.

The text is hand-written rather than generated from docstrings so it can show
the slash and prefix forms side by side. If you add or change a command, update
TOPICS below.
"""
from __future__ import annotations

from typing import Optional

import discord
from discord import app_commands
from discord.app_commands import Choice
from discord.ext import commands

LANCER_RED = 0xCF2020

# key → title / blurb (overview) / fields (detail page)
TOPICS: dict[str, dict] = {
    "start": {
        "title": "Getting started",
        "blurb": "Import your pilot and make your first roll.",
        "fields": [
            (
                "1. Export from comp/con",
                "Open your pilot → **Export → Save Pilot** and save the `.json` file.",
            ),
            (
                "2. Import it",
                "`/import file:<your .json>`\n"
                "or attach the file to a message and send `!import`.",
            ),
            (
                "3. Check your sheet",
                "`/sheet` — overview\n"
                "`/sheet section:Mech` — full mech stats",
            ),
            (
                "4. Roll something",
                "`/action item:<weapon or system>` — start typing and your gear autocompletes.\n"
                "Prefix version: `!a torch`.",
            ),
        ],
    },
    "sheet": {
        "title": "Character sheet",
        "blurb": "`/import` · `/sheet` · `/delete`",
        "fields": [
            (
                "Import",
                "`/import file:` · `!import` (attach the JSON; alias `!i`)\n"
                "Saves your pilot to this server. Importing again overwrites it.",
            ),
            (
                "View",
                "`/sheet [section]` · `!sheet [section]` (alias `!s`)\n"
                "Sections: `summary` (default), `pilot` (`p`), `mech` (`m`), "
                "`weapons` (`w`), `systems` (`sys`), `talents` (`t`)",
            ),
            (
                "Remove",
                "`/delete` · `!delete` — removes your character from this server.",
            ),
        ],
    },
    "vitals": {
        "title": "HP, heat & repairs",
        "blurb": "`/hp` · `/heat` · `/fr`",
        "fields": [
            (
                "HP",
                "`/hp [amount]` · `!hp [amount]`\n"
                "• blank — show HP\n"
                "• `+5` — heal 5\n"
                "• `-3` — take 3 damage\n"
                "• `10` — set HP to exactly 10\n"
                "Dropping to 0 HP rolls a structure check automatically.",
            ),
            (
                "Heat",
                "`/heat [amount]` · `!heat [amount]`\n"
                "• blank — show heat\n"
                "• `+4` — add 4 heat\n"
                "• `-2` — vent 2 heat\n"
                "• `0` — set heat to exactly 0\n"
                "Going over your heat cap rolls a stress check automatically.",
            ),
            (
                "Full Repair",
                "`/fr` · `!fr` (alias `!fullrepair`)\n"
                "Restores HP, heat, structure and stress, clears burn and "
                "statuses, and reloads LIMITED gear.",
            ),
        ],
    },
    "actions": {
        "title": "Weapons & systems",
        "blurb": "`/action` · `!a`",
        "fields": [
            (
                "Slash",
                "`/action item: [accuracy] [difficulty] [target] [target_user] [damage_bonus]`\n"
                "`item` autocompletes from your active mech. `target` autocompletes "
                "enemies in this channel and pilots on this server.",
            ),
            (
                "Prefix",
                "`!a torch`\n"
                "`!a beckoner acc 2` — +2 accuracy\n"
                "`!a lucifer diff 1` — +1 difficulty\n"
                "`!a torch -d 3` — +3 bonus damage\n"
                "`!a torch -t barricade a` — target an enemy\n"
                "`!a torch -t @Player` — target a pilot\n"
                "`!a` alone lists everything you can use.\n"
                "Put `-t <target>` **last** — it reads to the end of the line.",
            ),
            (
                "What happens",
                "Rolls d20 + Grit ± accuracy. A total of 20+ is a crit: damage dice are "
                "rolled twice and the higher result is kept. Buttons under the result "
                "apply damage and heat to the target (or to you, for self-damage and "
                "self-heat).",
            ),
        ],
    },
    "gm": {
        "title": "Encounters (GM)",
        "blurb": "`/npc add` · `list` · `show` · `activate` · `hp` · `heat` · `kill` · `fr` · `clear`",
        "fields": [
            (
                "Add",
                "`/npc add file: [file2…file5] [quantity]` · `!npc add [-qty N]`\n"
                "Attach NPC `.json` exports from comp/con. Duplicates are named A, B, C…",
            ),
            (
                "View",
                "`/npc list` · `!npc list` — roster\n"
                "`/npc show enemy:` · `!npc show <name>` — full statblock",
            ),
            (
                "Activate",
                "`/npc activate [enemies]` · `!npc activate [names]`\n"
                "Marks who is acting. Several names separated by commas; "
                "no names → pick with buttons.\n"
                "`/npc deactivate` · `!npc deactivate` — clear markers",
            ),
            (
                "Vitals",
                "`/npc hp enemy [amount]` · `!npc hp <name> [amount]`\n"
                "`+5` heals, `-5` damages (a bare `5` counts as `+5`). Structure checks are automatic.\n"
                "`/npc heat enemy [amount]` · `!npc heat <name> [amount]`\n"
                "`+4` adds heat, `-2` removes it, `0` clears it.\n"
                "`/npc fr enemy` · `!npc fr <name>` — full repair",
            ),
            (
                "Remove",
                "`/npc kill enemy` · `!npc kill <name>` — mark destroyed\n"
                "`/npc clear` · `!npc clear` — wipe the encounter (asks to confirm)",
            ),
        ],
    },
    "npca": {
        "title": "NPC actions (GM)",
        "blurb": "`/npca` · `!npca`",
        "fields": [
            (
                "Slash",
                "`/npca [enemy] [feature] [accuracy] [target] [target_user] [damage_bonus]`\n"
                "No `enemy` → uses the active enemy (`/npc activate` first). "
                "No `feature` → pick from a button menu. Everything autocompletes.",
            ),
            (
                "Prefix",
                "`!npca` — menu for the active enemy\n"
                "`!npca graviton lance` — use that weapon, tech or system\n"
                "`!npca <enemy> <feature>` — name the enemy explicitly\n"
                "`!npca graviton lance acc 1 -d 2 -t @Player`\n"
                "Put `-t <target>` **last**.",
            ),
            (
                "What happens",
                "Weapons roll 1d20 + the weapon's attack bonus ± accuracy, plus damage. "
                "Techs roll a tech attack. Systems, traits and reactions show their "
                "effect with any dice rolled. Buttons apply damage to the target and "
                "self-heat to the enemy.",
            ),
        ],
    },
}

# Extra words people might type after `!help`.
ALIASES = {
    "import": "sheet", "character": "sheet", "char": "sheet", "delete": "sheet",
    "hp": "vitals", "heat": "vitals", "fr": "vitals", "repair": "vitals",
    "action": "actions", "a": "actions", "attack": "actions", "weapons": "actions",
    "npc": "gm", "encounter": "gm", "enc": "gm", "gm": "gm",
    "npca": "npca", "enemy": "npca",
    "quickstart": "start", "getting-started": "start",
}


def overview_embed(note: str = "") -> discord.Embed:
    embed = discord.Embed(
        title="Lancer Bot — Help",
        description=(
            "Every command works two ways: **slash** (`/hp`) or **prefix** (`!hp`).\n"
            "Slash commands show what each option does and autocomplete your "
            "weapons, enemies and targets.\n"
            "Use `/help topic:<name>` (or `!help <name>`) for details."
            + (f"\n\n{note}" if note else "")
        ),
        color=LANCER_RED,
    )
    for key, t in TOPICS.items():
        embed.add_field(
            name=t["title"],
            value=f"{t['blurb']}\n`/help topic:{key}`",
            inline=False,
        )
    return embed


def topic_embed(key: str) -> discord.Embed:
    t = TOPICS[key]
    embed = discord.Embed(title=f"Help — {t['title']}", color=LANCER_RED)
    for name, value in t["fields"]:
        embed.add_field(name=name, value=value, inline=False)
    embed.set_footer(text="/help for the full topic list")
    return embed


def resolve_topic(raw: Optional[str]) -> Optional[str]:
    """Map whatever the user typed to a TOPICS key, or None."""
    if not raw:
        return None
    word = raw.strip().lower().lstrip("!/")
    if word in TOPICS:
        return word
    return ALIASES.get(word)


class HelpCog(commands.Cog, name="Help"):
    """In-Discord help for every command."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(
        name="help",
        aliases=["h", "commands"],
        description="Show what this bot can do",
    )
    @app_commands.describe(topic="What you want help with")
    @app_commands.choices(
        topic=[Choice(name=t["title"], value=key) for key, t in TOPICS.items()]
    )
    async def help_command(self, ctx: commands.Context, topic: Optional[str] = None):
        """Show what this bot can do. Usage: !help [topic]"""
        key = resolve_topic(topic)
        if key:
            embed = topic_embed(key)
        elif topic:
            embed = overview_embed(
                f"No help topic called `{topic}`. Pick one of the topics below."
            )
        else:
            embed = overview_embed()

        if ctx.interaction is not None:
            # Slash: only the person who asked sees it, so help doesn't spam the channel.
            await ctx.send(embed=embed, ephemeral=True)
        else:
            await ctx.reply(embed=embed, mention_author=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(HelpCog(bot))
