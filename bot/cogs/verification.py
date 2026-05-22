"""User verification via Verify button, math challenge, and role assignment."""

from __future__ import annotations

import asyncio
import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from bot.client import Bot
from bot.config import Config
from bot.utils.channels import (
    bot_can_manage_channel,
    configure_member_channel_access,
    get_text_channel,
    setup_guild_verification_channels,
    welcome_member_to_channel,
)
from bot.utils.database import VerificationDatabase
from bot.utils.logger import DiscordLogger

logger = logging.getLogger(__name__)

VERIFY_BUTTON_ID = "verify_button"
WELCOME_PANEL_TITLE = "Server verification"
MAX_MATH_ATTEMPTS = 3


def _generate_math_challenge() -> tuple[str, int]:
    """Return a question string and the correct integer answer."""
    a, b = random.randint(1, 12), random.randint(1, 12)
    op = random.choice(["+", "-", "*"])
    if op == "+":
        return f"What is {a} + {b}?", a + b
    if op == "-":
        hi, lo = max(a, b), min(a, b)
        return f"What is {hi} - {lo}?", hi - lo
    return f"What is {a} x {b}?", a * b


class MathAnswerModal(discord.ui.Modal, title="Verification"):
    """Modal for the math challenge answer."""

    def __init__(self, cog: "Verification", question: str) -> None:
        super().__init__()
        self.cog = cog
        self.answer_input = discord.ui.TextInput(
            label=question[:45],
            placeholder="Enter the number only",
            max_length=8,
        )
        self.add_item(self.answer_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Must acknowledge within 3 seconds — defer here before any other await.
        try:
            if not interaction.response.is_done():
                await interaction.response.defer(ephemeral=True)
        except discord.HTTPException as exc:
            await self.cog._notify_interaction_expired(interaction, exc)
            return
        await self.cog._complete_verification(
            interaction, self.answer_input.value, already_deferred=True
        )


class VerifyButton(discord.ui.Button):
    def __init__(self, cog: "Verification") -> None:
        super().__init__(
            label="Verify",
            style=discord.ButtonStyle.success,
            custom_id=VERIFY_BUTTON_ID,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.cog.handle_verify_click(interaction)


class VerifyView(discord.ui.View):
    def __init__(self, cog: "Verification") -> None:
        super().__init__(timeout=None)
        self.add_item(VerifyButton(cog))


class Verification(commands.Cog):
    """Verification flow, role assignment, and abuse protection."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.config: Config = bot.config
        self.db: VerificationDatabase = bot.db
        self.discord_logger: DiscordLogger = bot.discord_logger
        self._pending_verification: set[tuple[int, int]] = set()
        self._click_cooldowns: dict[tuple[int, int], float] = {}
        self._math_challenges: dict[tuple[int, int], int] = {}
        self._math_attempts: dict[tuple[int, int], int] = {}
        self._channel_permissions_configured = False
        self._channel_setup_error_logged = False
        self._welcome_panel_ensured = False

    async def cog_load(self) -> None:
        self.bot.add_view(VerifyView(self))
        self._math_challenges.clear()
        self._math_attempts.clear()
        self._pending_verification.clear()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if not self._channel_permissions_configured:
            await self._setup_guild_channel_permissions()
            self._channel_permissions_configured = True
        if not self._welcome_panel_ensured:
            await self._ensure_welcome_panel()
            self._welcome_panel_ensured = True

    def _welcome_panel_embed(self) -> discord.Embed:
        description = (
            "Welcome! Click **Verify** below and answer a quick math question "
            "to unlock the rest of the server."
        )
        embed = discord.Embed(
            title=WELCOME_PANEL_TITLE,
            description=description,
            color=discord.Color.blurple(),
        )
        if self.config.verification_timeout_minutes > 0:
            embed.set_footer(
                text=f"Complete verification within {self.config.verification_timeout_minutes} minutes"
            )
        return embed

    async def _channel_has_verify_panel(
        self, channel: discord.TextChannel
    ) -> bool:
        """Return True if the welcome channel already has a Verify button message."""
        if self.bot.user is None:
            return False
        try:
            async for message in channel.history(limit=40):
                if message.author.id != self.bot.user.id:
                    continue
                for row in message.components:
                    for child in row.children:
                        if getattr(child, "custom_id", None) == VERIFY_BUTTON_ID:
                            return True
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.warning("Could not read #%s history: %s", channel.name, exc)
        return False

    async def _ensure_welcome_panel(self) -> None:
        """Post a permanent Verify panel (existing members never trigger on_member_join)."""
        channel = await get_text_channel(
            self.bot,
            self.config.welcome_channel_id,
            guild_id=self.config.guild_id,
        )
        if channel is None:
            logger.error(
                "Cannot post welcome panel — channel %s not found.",
                self.config.welcome_channel_id,
            )
            return

        if await self._channel_has_verify_panel(channel):
            logger.info("Welcome panel already present in #%s.", channel.name)
            return

        try:
            message = await channel.send(
                embed=self._welcome_panel_embed(),
                view=VerifyView(self),
            )
            try:
                await message.pin()
            except discord.Forbidden:
                logger.warning(
                    "Posted welcome panel in #%s but could not pin (need Manage Messages).",
                    channel.name,
                )
            logger.info("Posted welcome panel with Verify button in #%s.", channel.name)
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.error("Failed to post welcome panel in #%s: %s", channel.name, exc)
            await self.discord_logger.log_error(
                "Welcome panel failed",
                f"Could not post Verify button in {channel.mention}: {exc}. "
                "Allow **Verification Bot** → **Send Messages**, **Embed Links**, and "
                "**Manage Messages** on `#welcome-channel` (and the category). "
                "Restart the bot after saving.",
            )

    async def _is_already_verified(self, member: discord.Member) -> bool:
        guild_id, user_id = member.guild.id, member.id
        if await self.db.is_verified(guild_id, user_id):
            return True
        if self._member_has_verified_role(member):
            await self.db.mark_verified(guild_id, user_id)
            return True
        return False

    def _cooldown_remaining(self, key: tuple[int, int]) -> float:
        seconds = self.config.verify_cooldown_seconds
        if seconds <= 0:
            return 0.0
        last_click = self._click_cooldowns.get(key)
        if last_click is None:
            return 0.0
        return max(0.0, seconds - (time.monotonic() - last_click))

    def _record_click(self, key: tuple[int, int]) -> None:
        if self.config.verify_cooldown_seconds > 0:
            self._click_cooldowns[key] = time.monotonic()

    async def _notify_interaction_expired(
        self,
        interaction: discord.Interaction,
        exc: discord.HTTPException,
    ) -> None:
        """Tell the user their button/modal session is no longer valid."""
        logger.warning("Interaction expired for %s: %s", interaction.user, exc)
        text = (
            "That verification session expired (often after a bot restart). "
            "Click **Verify** again to start fresh."
        )
        if isinstance(interaction.user, discord.Member):
            try:
                await interaction.user.send(f"(Verification bot)\n{text}")
            except discord.HTTPException:
                pass

    async def _reply_ephemeral(
        self,
        interaction: discord.Interaction,
        content: str,
        *,
        deferred: bool = False,
    ) -> None:
        """Send an ephemeral reply; fall back to DM if the interaction token expired."""
        use_followup = deferred or interaction.response.is_done()
        try:
            if use_followup:
                await interaction.followup.send(content, ephemeral=True)
            else:
                await interaction.response.send_message(content, ephemeral=True)
        except discord.HTTPException as exc:
            logger.warning("Could not send verification reply: %s", exc)
            if exc.code in (10062, 40060) and isinstance(interaction.user, discord.Member):
                expired_note = ""
                if exc.code == 10062:
                    expired_note = (
                        "\n\n(Session expired — click **Verify** again, "
                        "especially if the bot was just restarted.)"
                    )
                try:
                    await interaction.user.send(
                        f"(Verification bot)\n{content}{expired_note}",
                    )
                except discord.HTTPException:
                    pass

    def _get_verified_role(self, guild: discord.Guild) -> discord.Role | None:
        target = self.config.verified_role_name.lower()
        for role in guild.roles:
            if role.name.lower() == target:
                return role
        return None

    def _member_has_verified_role(self, member: discord.Member) -> bool:
        role = self._get_verified_role(member.guild)
        return role is not None and role in member.roles

    async def _assign_verified_role(self, member: discord.Member) -> tuple[bool, str]:
        guild = member.guild
        role_name = self.config.verified_role_name
        role = self._get_verified_role(guild)

        if role is None:
            await self.discord_logger.log_error(
                "Verified role missing",
                f'Role "{role_name}" was not found in {guild.name}.',
            )
            return (
                False,
                f'The role **{role_name}** does not exist. Please contact an administrator.',
            )

        if role in member.roles:
            return True, f"You are already verified with the **{role.name}** role."

        bot_member = guild.me
        if bot_member is None:
            return False, "Something went wrong. Please try again later."

        if role >= bot_member.top_role:
            await self.discord_logger.log_error(
                "Role hierarchy issue",
                f'Cannot assign "{role.name}" — bot role is too low in {guild.name}.',
            )
            return (
                False,
                "I cannot assign the verified role. Ask an admin to move my role above it.",
            )

        try:
            await member.add_roles(role, reason="User completed verification")
        except discord.Forbidden:
            await self.discord_logger.log_error(
                "Permission denied",
                f'Cannot assign "{role.name}" to {member} in {guild.name}.',
            )
            return (
                False,
                "I don't have permission to assign the verified role. Please contact an administrator.",
            )
        except discord.HTTPException as exc:
            await self.discord_logger.log_error(
                "Role assignment failed",
                f"{member} in {guild.name}: {exc}",
            )
            return False, "Failed to assign the verified role. Please try again later."

        channel_note = await self._grant_member_channel_access(member, role)
        message = f"You have been verified! The **{role.name}** role has been assigned."
        if channel_note:
            message = f"{message}\n\n{channel_note}"
        return True, message

    async def _resolve_setup_guild(self) -> discord.Guild | None:
        guild = self.bot.get_guild(self.config.guild_id)
        if guild is not None:
            return guild
        try:
            return await self.bot.fetch_guild(self.config.guild_id)
        except discord.HTTPException:
            return None

    async def _setup_guild_channel_permissions(self) -> None:
        if not self.config.auto_setup_channel_permissions:
            logger.info(
                "AUTO_SETUP_CHANNEL_PERMISSIONS is off; skipping channel permission setup."
            )
            return

        guild = await self._resolve_setup_guild()
        if guild is None:
            logger.warning("Guild %s not available for permission setup.", self.config.guild_id)
            return

        role = self._get_verified_role(guild)
        if role is None:
            await self.discord_logger.log_error(
                "Verified role missing",
                f'Role "{self.config.verified_role_name}" not found — cannot gate channels.',
            )
            return

        bot_member = guild.me
        if bot_member is None:
            return

        if self.config.welcome_channel_id == self.config.log_channel_id:
            await self.discord_logger.log_error(
                "Welcome and log channel are the same ID",
                (
                    f"Both use channel ID `{self.config.log_channel_id}`. "
                    "Set **WELCOME_CHANNEL_ID** to `#welcome-channel` and "
                    "**LOG_CHANNEL_ID** to `#verification` (or `#bot-logs`). "
                    "Right-click each channel → Copy Channel ID."
                ),
            )

        configured, failed = await setup_guild_verification_channels(
            guild,
            role,
            bot_member,
            welcome_channel_id=self.config.welcome_channel_id,
            log_channel_id=self.config.log_channel_id,
            member_channel_id=self.config.member_channel_id,
        )
        logger.info(
            "Channel permission setup: %s ok, %s failed (guild %s).",
            configured,
            failed,
            guild.name,
        )
        if failed > 0 and not self._channel_setup_error_logged:
            self._channel_setup_error_logged = True
            await self.discord_logger.log_error(
                "Channel permission setup incomplete",
                (
                    f"Configured {configured} channel(s), {failed} failed. "
                    "Give **Verification Bot** **Manage Channels** on every channel "
                    "(and the parent category), and place its role **above Verified**."
                ),
            )

    async def _grant_member_channel_access(
        self,
        member: discord.Member,
        role: discord.Role,
    ) -> str | None:
        if self.config.member_channel_id is None:
            return None

        channel = await get_text_channel(
            self.bot,
            self.config.member_channel_id,
            guild_id=member.guild.id,
        )
        if channel is None:
            return None

        if not self._channel_permissions_configured:
            if not await configure_member_channel_access(channel, role):
                return (
                    f"You are verified! Access to {channel.mention} may need an admin to "
                    "enable **Manage Channels** on the bot."
                )

        await welcome_member_to_channel(channel, member)
        return f"You now have access to {channel.mention}."

    async def handle_verify_click(self, interaction: discord.Interaction) -> None:
        """Start verification with a math challenge."""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await self._reply_ephemeral(
                interaction,
                "This button can only be used inside a server.",
            )
            return

        member = interaction.user
        key = (interaction.guild.id, member.id)

        if await self._is_already_verified(member):
            await self._reply_ephemeral(interaction, "You are already verified.")
            return

        remaining = self._cooldown_remaining(key)
        if remaining > 0:
            await self._reply_ephemeral(
                interaction,
                f"Please wait **{remaining:.0f}** seconds before trying again.",
            )
            return

        if key in self._pending_verification:
            await self._reply_ephemeral(
                interaction,
                "Your verification is already in progress. Please wait.",
            )
            return

        question, answer = _generate_math_challenge()
        self._math_challenges[key] = answer
        self._math_attempts[key] = 0
        self._record_click(key)

        if interaction.response.is_done():
            await self._reply_ephemeral(
                interaction,
                "That button was already used. Click **Verify** once and wait for the math question.",
                deferred=True,
            )
            return

        try:
            await interaction.response.send_modal(MathAnswerModal(self, question))
        except discord.HTTPException as exc:
            if exc.code in (40060, 10062):
                await self._notify_interaction_expired(
                    interaction,
                    exc,
                )
                return
            raise

    async def _complete_verification(
        self,
        interaction: discord.Interaction,
        raw_answer: str,
        *,
        already_deferred: bool = False,
    ) -> None:
        """Validate math answer and assign the verified role."""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return

        member = interaction.user
        guild = interaction.guild
        key = (guild.id, member.id)

        if not already_deferred:
            try:
                if not interaction.response.is_done():
                    await interaction.response.defer(ephemeral=True)
            except discord.HTTPException as exc:
                await self._notify_interaction_expired(interaction, exc)
                return

        self._pending_verification.add(key)
        try:
            if await self._is_already_verified(member):
                self._math_challenges.pop(key, None)
                await self._reply_ephemeral(
                    interaction, "You are already verified.", deferred=True
                )
                return

            expected = self._math_challenges.get(key)
            if expected is None:
                await self._reply_ephemeral(
                    interaction,
                    "No active verification. Click **Verify** again.",
                    deferred=True,
                )
                return

            try:
                user_answer = int(raw_answer.strip())
            except ValueError:
                await self._reply_ephemeral(
                    interaction,
                    "Please enter a valid number.",
                    deferred=True,
                )
                return

            if user_answer != expected:
                attempts = self._math_attempts.get(key, 0) + 1
                self._math_attempts[key] = attempts
                if attempts >= MAX_MATH_ATTEMPTS:
                    self._math_challenges.pop(key, None)
                    self._math_attempts.pop(key, None)
                    await self._reply_ephemeral(
                        interaction,
                        "Too many wrong answers. Click **Verify** to try again.",
                        deferred=True,
                    )
                    return
                remaining = MAX_MATH_ATTEMPTS - attempts
                await self._reply_ephemeral(
                    interaction,
                    f"Incorrect. You have **{remaining}** attempt(s) left.",
                    deferred=True,
                )
                return

            self._math_challenges.pop(key, None)
            self._math_attempts.pop(key, None)

            success, message = await self._assign_verified_role(member)

            if success:
                await self.db.mark_verified(guild.id, member.id)

            # Reply before staff logging so Discord gets a followup quickly.
            await self._reply_ephemeral(interaction, message, deferred=True)

            if success:
                role = self._get_verified_role(guild)
                member_channel = None
                if role and self.config.member_channel_id:
                    member_channel = await get_text_channel(
                        self.bot,
                        self.config.member_channel_id,
                        guild_id=guild.id,
                    )
                if role:
                    try:
                        await self.discord_logger.log_verified(
                            member, role, member_channel=member_channel
                        )
                    except discord.HTTPException as log_exc:
                        logger.warning(
                            "Verified %s but log embed failed: %s", member, log_exc
                        )
                logger.info("User verified | %s (%s)", member, member.id)

        except discord.HTTPException as exc:
            logger.exception("Verification API error for %s: %s", member, exc)
            await self.discord_logger.log_error("Verification API error", str(exc))
            await self._reply_ephemeral(
                interaction,
                "Something went wrong. Please try again later.",
                deferred=True,
            )
        except Exception as exc:
            logger.exception("Unexpected verification error for %s: %s", member, exc)
            await self.discord_logger.log_error("Unexpected verification error", str(exc))
            await self._reply_ephemeral(
                interaction,
                "An unexpected error occurred. Please try again later.",
                deferred=True,
            )
        finally:
            self._pending_verification.discard(key)

    async def _watch_verification_timeout(self, member: discord.Member) -> None:
        """Log if the member does not verify within the configured window."""
        minutes = self.config.verification_timeout_minutes
        if minutes <= 0:
            return

        await asyncio.sleep(minutes * 60)

        if await self.db.is_verified(member.guild.id, member.id):
            return
        if self._member_has_verified_role(member):
            return

        await self.discord_logger.log_timeout(member)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if await self._is_already_verified(member):
            return

        channel = await get_text_channel(
            self.bot,
            self.config.welcome_channel_id,
            guild_id=member.guild.id,
        )
        if channel is None:
            await self.discord_logger.log_error(
                "Welcome channel missing",
                f"WELCOME_CHANNEL_ID {self.config.welcome_channel_id} not found or invalid.",
            )
            return

        try:
            if await self._channel_has_verify_panel(channel):
                # Panel is already in the channel — DM only so other members
                # (e.g. Rina) do not see "@someone click Verify" spam.
                pass
            else:
                embed = discord.Embed(
                    title="Welcome!",
                    description=(
                        f"Welcome {member.mention}!\n\n"
                        "Click **Verify** below and solve a quick math question."
                    ),
                    color=discord.Color.blurple(),
                )
                embed.set_thumbnail(url=member.display_avatar.url)
                if self.config.verification_timeout_minutes > 0:
                    embed.set_footer(
                        text=f"Verify within {self.config.verification_timeout_minutes} minutes"
                    )
                await channel.send(
                    content=member.mention,
                    embed=embed,
                    view=VerifyView(self),
                    allowed_mentions=discord.AllowedMentions(users=[member]),
                )
            asyncio.create_task(self._watch_verification_timeout(member))
            await self._dm_verification_instructions(member, channel)
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.error("Failed to send verification prompt for %s: %s", member, exc)
            await self.discord_logger.log_error(
                "Welcome message failed",
                f"Could not send prompt for {member}: {exc}",
            )
            await self._dm_verification_instructions(member, channel)

    async def _dm_verification_instructions(
        self,
        member: discord.Member,
        welcome_channel: discord.TextChannel,
    ) -> None:
        """Tell the member where to verify (invite links do not open welcome automatically)."""
        try:
            await member.send(
                f"Welcome to **{member.guild.name}**!\n\n"
                f"Open {welcome_channel.mention} and click **Verify**, "
                "then answer the short math question to access the rest of the server."
            )
        except discord.Forbidden:
            logger.debug("Could not DM verification instructions to %s.", member)
        except discord.HTTPException as exc:
            logger.warning("DM failed for %s: %s", member, exc)

    @app_commands.command(
        name="verification_status",
        description="Check whether you are verified in this server",
    )
    async def verification_status(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )
            return

        member = interaction.user
        if await self._is_already_verified(member):
            await interaction.response.send_message(
                "You are verified.", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                "You are not verified yet. Use the **Verify** button in the verification welcome channel.",
                ephemeral=True,
            )


async def setup(bot: Bot) -> None:
    await bot.add_cog(Verification(bot))
    logger.info("Verification cog loaded")
