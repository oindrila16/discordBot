"""SQLite storage for verified users."""

from __future__ import annotations

import logging
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)


class VerificationDatabase:
    """Persists verified (guild_id, user_id) pairs across bot restarts."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open the database and ensure the schema exists."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        await self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS verified_users (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                verified_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (guild_id, user_id)
            )
            """
        )
        await self._conn.commit()
        logger.info("Connected to verification database: %s", self.db_path)

    async def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            await self._conn.close()
            self._conn = None
            logger.info("Verification database closed")

    async def is_verified(self, guild_id: int, user_id: int) -> bool:
        """Return True if the user is stored as verified for this guild."""
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")

        cursor = await self._conn.execute(
            "SELECT 1 FROM verified_users WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        return row is not None

    async def mark_verified(self, guild_id: int, user_id: int) -> None:
        """Record a user as verified (no-op if already stored)."""
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")

        await self._conn.execute(
            """
            INSERT OR IGNORE INTO verified_users (guild_id, user_id)
            VALUES (?, ?)
            """,
            (guild_id, user_id),
        )
        await self._conn.commit()
