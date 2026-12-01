"""
SQLite-backed character store for the Lancer bot.

Schema
------
characters
  guild_id    INTEGER  — Discord guild snowflake
  user_id     INTEGER  — Discord user snowflake
  callsign    TEXT     — for quick display / listing
  raw_json    TEXT     — the full comp/con export JSON (re-parsed on load)
  imported_at TEXT     — ISO-8601 timestamp

The raw comp/con JSON is stored verbatim so we never lose data and can
re-parse whenever the parser is updated.

One exception: some comp/con exports (e.g. a freshly built pilot that was never
opened in the combat view) carry every mech stat as 0 — max AND current. The
stats are filled in by utils.parser.normalize_export_json when a character is
saved, and again whenever an already-stored row is loaded, so the HP / heat /
structure / stress commands always read real numbers out of raw_json.
"""
from __future__ import annotations
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from utils.parser import LancerCharacter, parse_compcon_json, normalize_export_json

# ── config ────────────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent.parent / "data" / "characters.db"

# ── internal helpers ──────────────────────────────────────────────────────────

_local = threading.local()   # one connection per thread


def _conn() -> sqlite3.Connection:
    """Return (or create) the per-thread connection."""
    if not hasattr(_local, "conn"):
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(DB_PATH, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        _create_tables(con)
        _local.conn = con
    return _local.conn


def _create_tables(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS characters (
            guild_id    INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            callsign    TEXT    NOT NULL,
            raw_json    TEXT    NOT NULL,
            imported_at TEXT    NOT NULL,
            PRIMARY KEY (guild_id, user_id)
        )
    """)
    con.commit()


def _fetch_raw(guild_id: int, user_id: int) -> Optional[str]:
    """
    Return the stored JSON for a character (or None).

    If the stored export still has stats comp/con never computed (all zeros),
    they are filled in first and the fixed JSON is written back, so characters
    imported before this fix are repaired the first time they are loaded.
    """
    con = _conn()
    row = con.execute(
        "SELECT raw_json FROM characters WHERE guild_id=? AND user_id=?",
        (guild_id, user_id),
    ).fetchone()
    if row is None:
        return None

    raw = row["raw_json"]
    fixed = normalize_export_json(raw)
    if fixed is not None:
        con.execute(
            "UPDATE characters SET raw_json=? WHERE guild_id=? AND user_id=?",
            (fixed, guild_id, user_id),
        )
        con.commit()
        raw = fixed
    return raw


# ── public API ────────────────────────────────────────────────────────────────

def save(guild_id: int, user_id: int, char: LancerCharacter, raw_json: str) -> None:
    """Persist a character with its original raw JSON."""
    fixed = normalize_export_json(raw_json)
    if fixed is not None:
        raw_json = fixed

    now = datetime.now(timezone.utc).isoformat()
    con = _conn()
    con.execute(
        """
        INSERT INTO characters (guild_id, user_id, callsign, raw_json, imported_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            callsign    = excluded.callsign,
            raw_json    = excluded.raw_json,
            imported_at = excluded.imported_at
        """,
        (guild_id, user_id, char.pilot.callsign, raw_json, now),
    )
    con.commit()


def load(guild_id: int, user_id: int) -> Optional[LancerCharacter]:
    """Load and parse a character; returns None if not found."""
    raw = _fetch_raw(guild_id, user_id)
    if raw is None:
        return None
    return parse_compcon_json(raw)


def load_raw(guild_id: int, user_id: int) -> Optional[str]:
    """Return the raw JSON string for a character, or None."""
    return _fetch_raw(guild_id, user_id)


def save_raw(guild_id: int, user_id: int, callsign: str, raw_json: str) -> None:
    """Overwrite the stored JSON (used by HP/heat mutation)."""
    now = datetime.now(timezone.utc).isoformat()
    con = _conn()
    con.execute(
        """
        INSERT INTO characters (guild_id, user_id, callsign, raw_json, imported_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            callsign    = excluded.callsign,
            raw_json    = excluded.raw_json,
            imported_at = excluded.imported_at
        """,
        (guild_id, user_id, callsign, raw_json, now),
    )
    con.commit()


def delete(guild_id: int, user_id: int) -> bool:
    """Delete a character; returns True if a row was removed."""
    con = _conn()
    cur = con.execute(
        "DELETE FROM characters WHERE guild_id=? AND user_id=?",
        (guild_id, user_id),
    )
    con.commit()
    return cur.rowcount > 0


def list_guild(guild_id: int) -> list[dict]:
    """Return all characters registered in a guild (user_id, callsign, imported_at)."""
    rows = _conn().execute(
        "SELECT user_id, callsign, imported_at FROM characters WHERE guild_id=? ORDER BY callsign",
        (guild_id,),
    ).fetchall()
    return [dict(r) for r in rows]
