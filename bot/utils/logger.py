"""Send structured log embeds to the configured log channel."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import discord

logger = logging.getLogger(__name__)


class DiscordLogger:
    """Reusable Discord channel logger for bot events."""

    def __init__(self, bot: discord.Client, log_channel_id: int) -> None:
        self.bot = bot
        self.log_channel_id = log_channel_id

    async def get_log_channel(self) -> discord.TextChannel | None:
        """Resolve the log text channel from cache or the API."""
        channel = self.bot.get_channel(self.log_channel_id)

        if channel is None:
            try:
                channel = await self.bot.fetch_channel(self.log_channel_id)
            except discord.NotFound:
                logger.error(
                    "Log channel not found (ID: %s). Check LOG_CHANNEL_ID in .env.",
                    self.log_channel_id,
                )
                return None
            except discord.HTTPException as exc:
                logger.error(
                    "Failed to fetch log channel (ID: %s): %s",
                    self.log_channel_id,
                    exc,
                )
                return None

        if not isinstance(channel, discord.TextChannel):
            logger.error(
                "LOG_CHANNEL_ID (%s) is not a text channel (got %s).",
                self.log_channel_id,
                type(channel).__name__,
            )
            return None

        return channel

    async def send_log(
        self,
        title: str,
        description: str,
        *,
        color: discord.Color = discord.Color.blurple(),
        fields: list[tuple[str, str, bool]] | None = None,
    ) -> bool:
        """Send a log embed to the log channel."""
        channel = await self.get_log_channel()
        if channel is None:
            return False

        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=datetime.now(timezone.utc),
        )
        if fields:
            for name, value, inline in fields:
                embed.add_field(name=name, value=value[:1024], inline=inline)

        try:
            await channel.send(embed=embed)
            return True
        except discord.Forbidden:
            logger.error(
                "Missing permission to send logs to channel %s.",
                self.log_channel_id,
            )
            return False
        except discord.HTTPException as exc:
            logger.error("Failed to send log embed: %s", exc)
            return False

    async def log_join(self, member: discord.Member) -> bool:
        """Log when a user joins the server (staff log channel)."""
        return await self.send_log(
            title="User Joined",
            description=f"{member.mention} joined the server.",
            color=discord.Color.green(),
            fields=[
                ("User", f"{member} (`{member.id}`)", True),
                (
                    "Account Created",
                    discord.utils.format_dt(member.created_at, "R"),
                    True,
                ),
            ],
        )

    async def log_verified(
        self,
        member: discord.Member,
        role: discord.Role,
        *,
        member_channel: discord.TextChannel | None = None,
    ) -> bool:
        """Log when a user completes verification."""
        fields: list[tuple[str, str, bool]] = [
            ("User", f"{member} (`{member.id}`)", True),
            ("Role Assigned", role.mention, True),
        ]
        if member_channel is not None:
            fields.append(("Member Channel", member_channel.mention, True))

        return await self.send_log(
            title="User Verified",
            description=f"{member.mention} completed verification.",
            color=discord.Color.gold(),
            fields=fields,
        )

    async def log_timeout(self, member: discord.Member) -> bool:
        """Log when a user did not verify within the configured time."""
        return await self.send_log(
            title="Verification Timeout",
            description=f"{member.mention} has not completed verification in time.",
            color=discord.Color.orange(),
            fields=[("User", f"{member} (`{member.id}`)", True)],
        )

    async def log_error(self, context: str, details: str) -> bool:
        """Log an error for administrators."""
        return await self.send_log(
            title="Error",
            description=context,
            color=discord.Color.red(),
            fields=[("Details", details[:1024], False)],
        )
