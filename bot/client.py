"""Discord bot client and extension loading."""

from __future__ import annotations

import logging

import discord
from discord.ext import commands

from bot.config import Config
from bot.utils.database import VerificationDatabase
from bot.utils.logger import DiscordLogger

logger = logging.getLogger(__name__)

# Cog modules loaded at startup (order matters if cogs depend on each other)
COG_EXTENSIONS: tuple[str, ...] = (
    "bot.cogs.events",
    "bot.cogs.verification",
)


def create_intents() -> discord.Intents:
    """Gateway intents. Members intent is required for join/verify events."""
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    # Not required for buttons; kept for future prefix commands
    intents.message_content = True
    return intents


class Bot(commands.Bot):
    """Custom bot client with config and Discord channel logger attached."""

    config: Config
    discord_logger: DiscordLogger
    db: VerificationDatabase

    def __init__(self, config: Config) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned_or("!"),
            intents=create_intents(),
            help_command=None,
        )
        self.config = config
        self.discord_logger = DiscordLogger(self, config.log_channel_id)
        self.db = VerificationDatabase(config.database_path)

    async def setup_hook(self) -> None:
        """Open database, load cogs, and sync application commands."""
        await self.db.connect()
        await self._load_extensions()

        guild = discord.Object(id=self.config.guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        logger.info("Application commands synced to guild %s", self.config.guild_id)

    async def _load_extensions(self) -> None:
        """Load all cog extensions listed in COG_EXTENSIONS."""
        for extension in COG_EXTENSIONS:
            await self.load_extension(extension)
            logger.info("Loaded extension: %s", extension)

    async def on_ready(self) -> None:
        """Log when the bot is connected and ready."""
        if self.user is None:
            return

        guild_count = len(self.guilds)
        user_count = sum(g.member_count or 0 for g in self.guilds)
        ready_message = (
            f"Bot is ready | {self.user} (ID: {self.user.id}) | "
            f"Guilds: {guild_count} | Users: {user_count}"
        )
        print(ready_message)
        logger.info(ready_message)

    async def close(self) -> None:
        """Close database connection before shutting down."""
        await self.db.close()
        await super().close()
