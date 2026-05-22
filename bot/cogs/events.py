"""Guild event handlers."""

from __future__ import annotations

import logging
import time

import discord
from discord.ext import commands

from bot.client import Bot
from bot.utils.logger import DiscordLogger

logger = logging.getLogger(__name__)


class Events(commands.Cog):
    """Gateway event listeners."""

    discord_logger: DiscordLogger
    _join_log_debounce_seconds = 30.0

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.discord_logger = bot.discord_logger
        self._recent_join_logs: dict[tuple[int, int], float] = {}

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """Log when a user joins the server (staff log channel only)."""
        key = (member.guild.id, member.id)
        now = time.monotonic()
        last = self._recent_join_logs.get(key)
        if last is not None and now - last < self._join_log_debounce_seconds:
            return
        self._recent_join_logs[key] = now
        await self.discord_logger.log_join(member)


async def setup(bot: Bot) -> None:
    """Extension entry point called by discord.py."""
    await bot.add_cog(Events(bot))
    logger.info("Events cog loaded")
