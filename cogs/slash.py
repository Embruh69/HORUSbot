"""
Slash-command layer for the Lancer bot.

How it works
────────────
Every slash command is a thin adapter over the existing prefix commands:

  • A real ``commands.Context`` is built from the interaction, so the existing
    cog code (``ctx.reply``, ``ctx.typing()``, button views, …) runs unchanged.
  • Simple commands (/hp, /heat, /fr, /sheet, /import, /npc …) call the prefix
    command's callback directly, so ``/hp`` and ``!hp`` can never drift apart.
  • Commands whose prefix form uses free-text flags (``-t``, ``acc 2``, ``-d 3``)
    expose them as proper slash options, with autocomplete for your weapons and
    systems, enemies, enemy features and targets.

Nothing in the existing cogs needs to change.
"""
from __future__ import annotations

import re
from typing import Optional

import discord
from discord import app_commands
from discord.app_commands import Choice, Range
from discord.ext import commands

import utils.npc_storage as npc_storage
import utils.storage as storage
from utils.targeting import resolve_target

SHEET_SECTIONS = ["summary", "pilot", "mech", "weapons", "systems", "talents"]
_AMOUNT_RE = re.compile(r"[+-]?\d+")


# ── small helpers ─────────────────────────────────────────────────────────────

def _choice(label: str, value: str) -> Choice[str]:
    """Discord caps choice names and values at 100 characters."""
    return Choice(name=label[:100], value=value[:100])


def _matches(current: str, *texts: str) -> bool:
    cur = current.lower().strip()
    return not cur or any(cur in t.lower() for t in texts)


def _target_string(target: Optional[str], user: Optional[discord.abc.User]) -> str:
    """A picked player wins over typed text; players are passed as a mention."""
    if user is not None:
        return f"<@{user.id}>"
    return (target or "").strip()


def _features(enemy) -> list:
    return list(enemy.weapons) + list(enemy.systems)


def _find_features(query: str, enemy) -> list:
    """Exact name first (autocomplete gives exact names), then the fuzzy match."""
    from cogs.encounter import _fuzzy_feature  # lazy: avoids import-order issues

    q = query.strip().lower()
    exact = [f for f in _features(enemy) if f.name.lower() == q]
    return exact or _fuzzy_feature(query, enemy)


async def _reject_bad_amount(interaction: discord.Interaction, amount: Optional[str]) -> bool:
    """True (after telling the user) if amount isn't a number like 5, +5 or -3."""
    if amount is None or _AMOUNT_RE.fullmatch(amount.strip()):
        return False
    await interaction.response.send_message(
        "Amount must be a number like `5`, `+5` or `-3`.", ephemeral=True
    )
    return True


# ═════════════════════════════════════════════════════════════════════════════
# Cog
# ═════════════════════════════════════════════════════════════════════════════

class SlashCog(commands.Cog, name="Slash"):
    """Slash-command versions of every prefix command."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── plumbing ──────────────────────────────────────────────────────────────

    async def _ctx(
        self,
        interaction: discord.Interaction,
        attachments: Optional[list[discord.Attachment]] = None,
    ) -> commands.Context:
        ctx = await commands.Context.from_interaction(interaction)
        if attachments is not None:
            # Prefix commands read ctx.message.attachments; slash attachments
            # arrive as options, so hand them over explicitly.
            ctx.message.attachments = attachments
        return ctx

    async def _invoke(
        self,
        interaction: discord.Interaction,
        command_name: str,
        *args,
        attachments: Optional[list[discord.Attachment]] = None,
        **kwargs,
    ) -> None:
        """Run an existing prefix command (by qualified name) for this interaction."""
        command = self.bot.get_command(command_name)
        if command is None:
            raise RuntimeError(f"Prefix command {command_name!r} is not loaded.")
        ctx = await self._ctx(interaction, attachments)
        await ctx.invoke(command, *args, **kwargs)

    # ══════════════════════════════════════════════════════════════════════════
    # Pilot / character
    # ══════════════════════════════════════════════════════════════════════════

    @app_commands.command(name="import", description="Import your comp/con pilot (Export → Save Pilot)")
    @app_commands.describe(file="The .json file exported from comp/con")
    @app_commands.guild_only()
    async def import_(self, interaction: discord.Interaction, file: discord.Attachment):
        await self._invoke(interaction, "import", attachments=[file])

    @app_commands.command(name="sheet", description="Show your character sheet")
    @app_commands.describe(section="Which part to show (default: summary)")
    @app_commands.choices(section=[Choice(name=s.title(), value=s) for s in SHEET_SECTIONS])
    @app_commands.guild_only()
    async def sheet(self, interaction: discord.Interaction, section: str = "summary"):
        await self._invoke(interaction, "sheet" if section == "summary" else f"sheet {section}")

    @app_commands.command(name="delete", description="Remove your imported character from this server")
    @app_commands.guild_only()
    async def delete(self, interaction: discord.Interaction):
        await self._invoke(interaction, "delete")

    # ══════════════════════════════════════════════════════════════════════════
    # Mech vitals
    # ══════════════════════════════════════════════════════════════════════════

    @app_commands.command(name="hp", description="Show or change your mech's HP")
    @app_commands.describe(amount="+5 heals, -3 damages, 10 sets HP to 10. Leave blank to view.")
    @app_commands.guild_only()
    async def hp(self, interaction: discord.Interaction, amount: Optional[str] = None):
        await self._invoke(interaction, "hp", amount=amount)

    @app_commands.command(name="heat", description="Show or change your mech's heat")
    @app_commands.describe(amount="+4 adds heat, -2 removes it, 0 clears it. Leave blank to view.")
    @app_commands.guild_only()
    async def heat(self, interaction: discord.Interaction, amount: Optional[str] = None):
        await self._invoke(interaction, "heat", amount=amount)

    @app_commands.command(name="fr", description="Full Repair your active mech")
    @app_commands.guild_only()
    async def fr(self, interaction: discord.Interaction):
        await self._invoke(interaction, "fr")

    # ══════════════════════════════════════════════════════════════════════════
    # Weapons & systems
    # ══════════════════════════════════════════════════════════════════════════

    @app_commands.command(name="action", description="Use a weapon or system on your active mech")
    @app_commands.describe(
        item="Weapon or system (start typing to search yours)",
        accuracy="Accuracy dice",
        difficulty="Difficulty dice",
        target="Enemy or pilot being hit; buttons on the result apply the damage",
        target_user="Pick a player directly (overrides target)",
        damage_bonus="Flat extra damage on top of the roll",
    )
    @app_commands.guild_only()
    async def action(
        self,
        interaction: discord.Interaction,
        item: str,
        accuracy: Range[int, 0, 9] = 0,
        difficulty: Range[int, 0, 9] = 0,
        target: Optional[str] = None,
        target_user: Optional[discord.Member] = None,
        damage_bonus: Range[int, 0, 99] = 0,
    ):
        # Rebuild the prefix flag syntax: `-t` must come last (it reads to the end).
        parts = [item.strip()]
        if accuracy:
            parts += ["acc", str(accuracy)]
        if difficulty:
            parts += ["diff", str(difficulty)]
        if damage_bonus:
            parts += ["-d", str(damage_bonus)]
        tgt = _target_string(target, target_user)
        if tgt:
            parts += ["-t", tgt]
        await self._invoke(interaction, "action", *parts)

    # ══════════════════════════════════════════════════════════════════════════
    # NPC actions (GM)
    # ══════════════════════════════════════════════════════════════════════════

    @app_commands.command(name="npca", description="GM: make an enemy use a weapon, tech or system")
    @app_commands.describe(
        enemy="Acting enemy (default: the active enemy)",
        feature="Weapon, tech or system to use (blank = pick from a menu)",
        accuracy="Extra accuracy dice",
        target="Enemy or pilot being attacked",
        target_user="Pick a player directly (overrides target)",
        damage_bonus="Flat extra damage on top of the roll",
    )
    @app_commands.guild_only()
    async def npca(
        self,
        interaction: discord.Interaction,
        enemy: Optional[str] = None,
        feature: Optional[str] = None,
        accuracy: Range[int, 0, 9] = 0,
        target: Optional[str] = None,
        target_user: Optional[discord.Member] = None,
        damage_bonus: Range[int, 0, 99] = 0,
    ):
        # Routed here rather than through the prefix `!npca` text parser: the
        # enemy and feature are separate options, so there's nothing to guess.
        enc = self.bot.get_cog("Encounter")
        if enc is None:
            raise RuntimeError("Encounter cog is not loaded.")

        ctx = await self._ctx(interaction)
        gid, cid = interaction.guild_id, interaction.channel_id

        alive = npc_storage.list_enemies(gid, cid)
        if not alive:
            await ctx.reply(
                "No enemies in this encounter. Use `/npc add` to add some.",
                mention_author=False,
            )
            return

        # Target
        resolved = None
        raw_target = _target_string(target, target_user)
        if raw_target:
            members = {m.id: m.display_name for m in ctx.guild.members} if ctx.guild else {}
            resolved = resolve_target(gid, cid, raw_target, members)
            if resolved is None:
                await ctx.reply(
                    f"Could not resolve target **\"{raw_target}\"**. Continuing without a target.",
                    mention_author=False,
                )

        # Who is acting?
        if enemy:
            chosen = npc_storage.resolve_enemy_slug(gid, cid, enemy)
            if chosen is None:
                names = ", ".join(f"**{e.display_name}**" for e in alive)
                await ctx.reply(
                    f"No enemy matching **\"{enemy}\"**. Available: {names}",
                    mention_author=False,
                )
                return
            pool = [chosen]
        else:
            pool = [e for e in alive if e.is_active]
            if not pool:
                await ctx.reply(
                    "No active enemies. Pick one with the `enemy` option, "
                    "or run `/npc activate` first.",
                    mention_author=False,
                )
                return

        # No feature → menu
        if not feature:
            actor = pool[0] if len(pool) == 1 else await enc._pick_active_enemy(ctx, pool)
            if actor is None:
                return
            await enc._show_feature_picker(ctx, actor, accuracy, resolved, damage_bonus)
            return

        # Feature given → find it on the acting enemy/enemies
        pairs, seen = [], set()
        for e in pool:
            for f in _find_features(feature, e):
                if (e.slug, f.name) not in seen:
                    seen.add((e.slug, f.name))
                    pairs.append((e, f))

        if not pairs:
            scope = pool[0].display_name if len(pool) == 1 else "the active enemies"
            available = ", ".join(f"**{f.name}**" for e in pool for f in _features(e))
            await ctx.reply(
                f"No feature matching **\"{feature}\"** on {scope}.\nAvailable: {available}"[:1900],
                mention_author=False,
            )
            return

        if len(pairs) == 1:
            actor, feat = pairs[0]
        else:
            picked = await enc._pick_enemy_feature(ctx, pairs)
            if picked is None:
                return
            actor, feat = picked

        async with ctx.typing():
            await enc._execute_feature(ctx, actor, feat, accuracy, resolved, damage_bonus)

    # ══════════════════════════════════════════════════════════════════════════
    # /npc … (GM encounter management)
    # ══════════════════════════════════════════════════════════════════════════

    npc = app_commands.Group(
        name="npc",
        description="GM tools for managing an encounter",
        guild_only=True,
    )

    @npc.command(name="add", description="Add NPCs to this channel's encounter from comp/con exports")
    @app_commands.describe(
        file="NPC .json export from comp/con",
        file2="Another NPC file",
        file3="Another NPC file",
        file4="Another NPC file",
        file5="Another NPC file",
        quantity="Copies of each NPC (they get A, B, C… suffixes)",
    )
    async def npc_add(
        self,
        interaction: discord.Interaction,
        file: discord.Attachment,
        file2: Optional[discord.Attachment] = None,
        file3: Optional[discord.Attachment] = None,
        file4: Optional[discord.Attachment] = None,
        file5: Optional[discord.Attachment] = None,
        quantity: Range[int, 1, 26] = 1,
    ):
        files = [f for f in (file, file2, file3, file4, file5) if f is not None]
        await self._invoke(interaction, "npc add", "-qty", str(quantity), attachments=files)

    @npc.command(name="list", description="Show the encounter roster")
    async def npc_list(self, interaction: discord.Interaction):
        await self._invoke(interaction, "npc list")

    @npc.command(name="show", description="Show an enemy's full statblock")
    @app_commands.describe(enemy="Which enemy")
    async def npc_show(self, interaction: discord.Interaction, enemy: str):
        await self._invoke(interaction, "npc show", name=enemy)

    @npc.command(name="activate", description="Mark enemies as active (blank = pick with buttons)")
    @app_commands.describe(enemies="Enemy name, or several separated by commas")
    async def npc_activate(self, interaction: discord.Interaction, enemies: Optional[str] = None):
        await self._invoke(interaction, "npc activate", names=enemies or "")

    @npc.command(name="deactivate", description="Clear all active markers (end of the NPC turn)")
    async def npc_deactivate(self, interaction: discord.Interaction):
        await self._invoke(interaction, "npc deactivate")

    @npc.command(name="hp", description="Show or change an enemy's HP")
    @app_commands.describe(
        enemy="Which enemy",
        amount="+5 heals, -5 damages. Leave blank to view.",
    )
    async def npc_hp(self, interaction: discord.Interaction, enemy: str, amount: Optional[str] = None):
        if await _reject_bad_amount(interaction, amount):
            return
        args = f"{enemy} {amount.strip()}" if amount else enemy
        await self._invoke(interaction, "npc hp", args=args)

    @npc.command(name="heat", description="Show or change an enemy's heat")
    @app_commands.describe(
        enemy="Which enemy",
        amount="+4 adds heat, -2 removes it, 0 clears it. Leave blank to view.",
    )
    async def npc_heat(self, interaction: discord.Interaction, enemy: str, amount: Optional[str] = None):
        if await _reject_bad_amount(interaction, amount):
            return
        args = f"{enemy} {amount.strip()}" if amount else enemy
        await self._invoke(interaction, "npc heat", args=args)

    @npc.command(name="kill", description="Mark an enemy as destroyed")
    @app_commands.describe(enemy="Which enemy")
    async def npc_kill(self, interaction: discord.Interaction, enemy: str):
        await self._invoke(interaction, "npc kill", name=enemy)

    @npc.command(name="fr", description="Full repair an enemy")
    @app_commands.describe(enemy="Which enemy")
    async def npc_fr(self, interaction: discord.Interaction, enemy: str):
        await self._invoke(interaction, "npc fr", name=enemy)

    @npc.command(name="clear", description="Wipe the whole encounter (asks for confirmation)")
    async def npc_clear(self, interaction: discord.Interaction):
        await self._invoke(interaction, "npc clear")

    # ══════════════════════════════════════════════════════════════════════════
    # Autocomplete
    # ══════════════════════════════════════════════════════════════════════════

    @action.autocomplete("item")
    async def _item_ac(self, interaction: discord.Interaction, current: str) -> list[Choice[str]]:
        """The invoking player's weapons and systems."""
        if interaction.guild_id is None:
            return []
        try:
            char = storage.load(interaction.guild_id, interaction.user.id)
        except Exception:
            return []
        mech = char.active_mech if char else None
        if mech is None:
            return []

        out, seen = [], set()
        for w in mech.weapons:
            if w.name not in seen and _matches(current, w.name):
                seen.add(w.name)
                out.append(_choice(f"{w.name} · {w.weapon_type}", w.name))
        for s in mech.systems:
            if s.name not in seen and _matches(current, s.name):
                seen.add(s.name)
                out.append(_choice(f"{s.name} · {s.type or 'System'}", s.name))
        return out[:25]

    @action.autocomplete("target")
    @npca.autocomplete("target")
    async def _target_ac(self, interaction: discord.Interaction, current: str) -> list[Choice[str]]:
        """Enemies in this channel's encounter, then pilots on this server."""
        if interaction.guild_id is None:
            return []
        out = []
        try:
            for e in npc_storage.list_enemies(interaction.guild_id, interaction.channel_id):
                if _matches(current, e.display_name):
                    out.append(_choice(f"{e.display_name} · enemy", e.display_name))
            for row in storage.list_guild(interaction.guild_id):
                if _matches(current, row["callsign"]):
                    out.append(_choice(f"{row['callsign']} · pilot", row["callsign"]))
        except Exception:
            return []
        return out[:25]

    @npca.autocomplete("enemy")
    @npc_show.autocomplete("enemy")
    @npc_hp.autocomplete("enemy")
    @npc_heat.autocomplete("enemy")
    @npc_kill.autocomplete("enemy")
    @npc_fr.autocomplete("enemy")
    @npc_activate.autocomplete("enemies")
    async def _enemy_ac(self, interaction: discord.Interaction, current: str) -> list[Choice[str]]:
        """Enemies in this channel. Comma-aware so /npc activate can take several."""
        if interaction.guild_id is None:
            return []
        head, comma, tail = current.rpartition(",")
        prefix = f"{head.strip()}, " if comma else ""
        out = []
        try:
            for e in npc_storage.list_enemies(interaction.guild_id, interaction.channel_id):
                if _matches(tail, e.display_name):
                    label = e.display_name + (" · active" if e.is_active else "")
                    out.append(_choice(prefix + label, prefix + e.display_name))
        except Exception:
            return []
        return out[:25]

    @npca.autocomplete("feature")
    async def _feature_ac(self, interaction: discord.Interaction, current: str) -> list[Choice[str]]:
        """Features of the chosen enemy, or of the active enemies if none chosen yet."""
        if interaction.guild_id is None:
            return []
        gid, cid = interaction.guild_id, interaction.channel_id
        try:
            picked = getattr(interaction.namespace, "enemy", None)
            if picked:
                e = npc_storage.resolve_enemy_slug(gid, cid, picked)
                pool = [e] if e else []
            else:
                pool = [e for e in npc_storage.list_enemies(gid, cid) if e.is_active]
        except Exception:
            return []

        out, seen = [], set()
        for e in pool:
            for f in _features(e):
                if (e.slug, f.name) in seen or not _matches(current, f.name):
                    continue
                seen.add((e.slug, f.name))
                kind = getattr(f, "weapon_type", None) or getattr(f, "system_type", "")
                who = f" · {e.display_name}" if len(pool) > 1 else ""
                out.append(_choice(f"{f.name} · {kind}{who}", f.name))
        return out[:25]

    # ══════════════════════════════════════════════════════════════════════════
    # Errors
    # ══════════════════════════════════════════════════════════════════════════

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        # The tree's default handler still logs the traceback; this just makes
        # sure the user isn't left staring at "The application did not respond".
        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error
        name = interaction.command.qualified_name if interaction.command else "?"
        text = (
            f"Something went wrong running `/{name}` (`{type(original).__name__}`). "
            "Try again, or use the `!` version of the command."
        )
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(SlashCog(bot))
