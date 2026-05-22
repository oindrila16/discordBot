"""Helpers for member-only channels after verification."""

from __future__ import annotations

import logging

import discord

logger = logging.getLogger(__name__)


async def get_text_channel(
    bot: discord.Client,
    channel_id: int,
    *,
    guild_id: int | None = None,
) -> discord.TextChannel | None:
    """Fetch a text channel by ID and optionally confirm it belongs to a guild."""
    channel = bot.get_channel(channel_id)

    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.NotFound:
            logger.error("Channel not found (ID: %s).", channel_id)
            return None
        except discord.HTTPException as exc:
            logger.error("Failed to fetch channel (ID: %s): %s", channel_id, exc)
            return None

    if not isinstance(channel, discord.TextChannel):
        logger.error("Channel %s is not a text channel.", channel_id)
        return None

    if guild_id is not None and channel.guild.id != guild_id:
        logger.error(
            "Channel %s is in guild %s, expected %s.",
            channel_id,
            channel.guild.id,
            guild_id,
        )
        return None

    return channel


def bot_can_manage_channel(channel: discord.TextChannel) -> tuple[bool, str]:
    """
    Check whether the bot may edit permissions on this channel.

    Returns:
        (allowed, reason_if_denied)
    """
    me = channel.guild.me
    if me is None:
        return False, "Bot member not available in this server."

    guild_ok = me.guild_permissions.manage_channels
    channel_ok = channel.permissions_for(me).manage_channels

    if guild_ok and channel_ok:
        return True, ""

    if not guild_ok:
        return (
            False,
            "Bot role is missing **Manage Channels** at the server level "
            "(Server Settings → Roles → Verification Bot).",
        )
    return (
        False,
        f"Bot cannot manage permissions in {channel.mention}. "
        f"Open that channel → Edit Channel → Permissions → allow **Verification Bot** "
        "→ **Manage Channels** (and check the parent category if it has one).",
    )


async def configure_member_channel_access(
    channel: discord.TextChannel,
    verified_role: discord.Role,
) -> bool:
    """
    Allow the verified role to view the member channel; hide it from @everyone.

    Requires the bot to have Manage Channels permission.
    """
    allowed, reason = bot_can_manage_channel(channel)
    if not allowed:
        logger.error(
            "Cannot configure #%s: %s",
            channel.name,
            reason,
        )
        return False

    everyone = channel.guild.default_role

    try:
        await channel.set_permissions(
            verified_role,
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )
        await channel.set_permissions(
            everyone,
            view_channel=False,
        )
        logger.info(
            "Configured #%s for verified role %s",
            channel.name,
            verified_role.name,
        )
        return True
    except discord.Forbidden:
        logger.error(
            "Discord rejected permission changes on #%s. "
            "Ensure bot role is above Verified and has Manage Channels "
            "(server role + channel override).",
            channel.name,
        )
        return False
    except discord.HTTPException as exc:
        logger.error("Failed to configure #%s permissions: %s", channel.name, exc)
        return False


async def configure_welcome_channel_access(
    channel: discord.TextChannel,
    bot_member: discord.Member,
) -> bool:
    """Let @everyone see the welcome channel; let the bot post the Verify panel."""
    allowed, reason = bot_can_manage_channel(channel)
    if not allowed:
        logger.error("Cannot configure welcome #%s: %s", channel.name, reason)
        return False

    everyone = channel.guild.default_role
    bot_role = bot_member.top_role

    try:
        await channel.set_permissions(
            everyone,
            view_channel=True,
            read_message_history=True,
            send_messages=False,
        )
    except (discord.Forbidden, discord.HTTPException) as exc:
        logger.error("Failed to configure @everyone on #%s: %s", channel.name, exc)
        return False

    try:
        # Use the bot role (not the member object); omit manage_messages unless
        # the bot has it server-wide — requesting it here causes 403 for many bots.
        await channel.set_permissions(
            bot_role,
            view_channel=True,
            send_messages=True,
            embed_links=True,
            read_message_history=True,
        )
        logger.info(
            "Configured welcome channel #%s (@everyone view, bot can post)",
            channel.name,
        )
        return True
    except (discord.Forbidden, discord.HTTPException) as exc:
        logger.error(
            "Configured #%s for @everyone but bot cannot post (%s). "
            "On #%s → Permissions → %s → allow Send Messages + Embed Links.",
            channel.name,
            exc,
            channel.name,
            bot_role.name,
        )
        return False


async def configure_log_channel_access(
    channel: discord.TextChannel,
    bot_member: discord.Member,
) -> bool:
    """Hide the log channel from @everyone; keep it visible to the bot."""
    allowed, reason = bot_can_manage_channel(channel)
    if not allowed:
        logger.error("Cannot configure log #%s: %s", channel.name, reason)
        return False

    everyone = channel.guild.default_role
    try:
        await channel.set_permissions(
            everyone,
            view_channel=False,
        )
        await channel.set_permissions(
            bot_member,
            view_channel=True,
            send_messages=True,
            embed_links=True,
            read_message_history=True,
        )
        logger.info("Configured log channel #%s (staff only)", channel.name)
        return True
    except (discord.Forbidden, discord.HTTPException) as exc:
        logger.error("Failed to configure log #%s: %s", channel.name, exc)
        return False


async def configure_gated_text_channel(
    channel: discord.TextChannel,
    verified_role: discord.Role,
) -> bool:
    """Hide a channel from @everyone until the member has the verified role."""
    allowed, _ = bot_can_manage_channel(channel)
    if not allowed:
        return False

    everyone = channel.guild.default_role
    try:
        await channel.set_permissions(
            verified_role,
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )
        await channel.set_permissions(
            everyone,
            view_channel=False,
        )
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


async def _resolve_text_channel(
    guild: discord.Guild,
    channel_id: int,
) -> discord.TextChannel | None:
    """Load a text channel by ID from cache or the API."""
    channel = guild.get_channel(channel_id)
    if isinstance(channel, discord.TextChannel):
        return channel
    try:
        fetched = await guild.fetch_channel(channel_id)
    except (discord.NotFound, discord.HTTPException) as exc:
        logger.error("Channel %s not found in %s: %s", channel_id, guild.name, exc)
        return None
    if isinstance(fetched, discord.TextChannel):
        return fetched
    logger.error("Channel %s is not a text channel.", channel_id)
    return None


async def setup_guild_verification_channels(
    guild: discord.Guild,
    verified_role: discord.Role,
    bot_member: discord.Member,
    *,
    welcome_channel_id: int,
    log_channel_id: int,
    member_channel_id: int | None,
) -> tuple[int, int]:
    """
    Apply verification gate permissions across text channels.

    - Welcome: visible to everyone (verify here)
    - Log: hidden from everyone, visible to bot
    - Member + all other text channels: verified role only
    """
    configured = 0
    failed = 0
    same_welcome_and_log = welcome_channel_id == log_channel_id

    if same_welcome_and_log:
        logger.warning(
            "WELCOME_CHANNEL_ID and LOG_CHANNEL_ID are the same (%s). "
            "Using combined mode: channel stays visible to @everyone for verify + logs.",
            welcome_channel_id,
        )

    welcome = await _resolve_text_channel(guild, welcome_channel_id)
    if welcome is not None:
        if await configure_welcome_channel_access(welcome, bot_member):
            configured += 1
            logger.info(
                "Welcome channel: #%s (ID %s)",
                welcome.name,
                welcome_channel_id,
            )
        else:
            failed += 1

    if not same_welcome_and_log:
        log_ch = await _resolve_text_channel(guild, log_channel_id)
        if log_ch is not None:
            if await configure_log_channel_access(log_ch, bot_member):
                configured += 1
                logger.info(
                    "Log channel: #%s (ID %s)",
                    log_ch.name,
                    log_channel_id,
                )
            else:
                failed += 1

    if member_channel_id is not None:
        member_ch = await _resolve_text_channel(guild, member_channel_id)
        if member_ch is not None:
            if await configure_member_channel_access(member_ch, verified_role):
                configured += 1
            else:
                failed += 1

    skip_ids = {welcome_channel_id, log_channel_id}
    if member_channel_id is not None:
        skip_ids.add(member_channel_id)

    text_channels = list(guild.text_channels)
    if not text_channels:
        try:
            fetched = await guild.fetch_channels()
            text_channels = [c for c in fetched if isinstance(c, discord.TextChannel)]
        except discord.HTTPException as exc:
            logger.error("Could not fetch channels for %s: %s", guild.name, exc)
            text_channels = []

    for channel in text_channels:
        if channel.id in skip_ids:
            continue
        if await configure_gated_text_channel(channel, verified_role):
            configured += 1
        else:
            failed += 1

    return configured, failed


async def welcome_member_to_channel(
    channel: discord.TextChannel,
    member: discord.Member,
) -> bool:
    """Notify a verified member that they can access the channel."""
    embed = discord.Embed(
        title="Access granted",
        description=(
            f"Welcome {member.mention}!\n\n"
            f"You are verified and can now use {channel.mention}."
        ),
        color=discord.Color.green(),
    )

    try:
        await channel.send(
            content=member.mention,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=[member]),
        )
        return True
    except discord.Forbidden:
        logger.error("Cannot send welcome in #%s for %s.", channel.name, member)
        return False
    except discord.HTTPException as exc:
        logger.error("Failed to welcome %s in #%s: %s", member, channel.name, exc)
        return False
