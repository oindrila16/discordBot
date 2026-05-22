"""
Bot entry point.

Run from the project root:
    python -m bot.main
"""

from __future__ import annotations

import asyncio
import logging
import sys

from bot.client import Bot
from bot.config import ConfigError, load_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    """Load configuration, start the bot, and connect to Discord."""
    try:
        config = load_config()
    except ConfigError as exc:
        logger.error("%s", exc)
        sys.exit(1)

    logger.info("Starting bot...")
    bot = Bot(config)

    async with bot:
        await bot.start(config.token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
