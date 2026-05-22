# Discord Verification Bot

A small Python bot for Discord servers that want a proper verify gate without the headache.

Someone joins → they only see a welcome channel → they click **Verify** → answer a quick math question → they get your **Verified** role → the rest of the server unlocks. Logs go to a separate staff channel so new members are not staring at “User Joined” embeds wondering where the button went.

Built with [discord.py](https://github.com/Rapptz/discord.py), `python-dotenv`, and a little SQLite database so verified users stay verified even after a restart.

---

## What members experience

1. They join the server (usually via your invite link).
2. They only see **`#welcome-channel`** at first — other channels stay hidden.
3. They open the pinned bot message **“Server verification”** and click the green **Verify** button.
4. A math question pops up (anti-bot, lightweight).
5. They get the **Verified** role and can see **`#general`**, **`#hidden-channel`**, or whatever you’ve gated.
6. They may get a DM pointing them to the welcome channel (helpful when the invite opens the wrong place).

Staff see join / verify / error / timeout logs in your **log channel** — keep that separate from welcome.

---

## What the bot handles for you

- **Permanent Verify panel** in the welcome channel (posted on startup, not only when someone joins).
- **Per-join welcome ping** when new people arrive (if the panel already exists, they get a short @mention instead of a duplicate button).
- **Auto channel permissions** on startup (can be turned off) — hides channels from `@everyone` until verified.
- **SQLite persistence** — no double-verifying after restarts.
- **Cooldown** between verify attempts (default 10 seconds).
- **Max 3 wrong math answers** per attempt.
- **Verification timeout log** if someone never verifies in time.
- **`/verification_status`** slash command.

Voice is not used — you can ignore PyNaCl / davey warnings in the console.

---

## What you need

- Python **3.11+**
- A Discord server you can manage
- About 15 minutes in the [Developer Portal](https://discord.com/developers/applications)

---

## Recommended channel layout

Use **different channels** for welcome vs logs. Same ID for both works on paper but confuses everyone in practice.

| Channel | Purpose | `.env` variable | Who sees it |
|---------|---------|-----------------|-------------|
| `#welcome-channel` | Verify panel + button | `WELCOME_CHANNEL_ID` | Everyone until verified |
| `#verification` or `#bot-logs` | Staff logs only | `LOG_CHANNEL_ID` | You + the bot (hide from `@everyone`) |
| `#general`, `#hidden-channel`, … | Real server content | (gated automatically) | **Verified** role only |
| Optional members channel | Extra welcome after verify | `MEMBER_CHANNEL_ID` | **Verified** only |

Turn on **Developer Mode** in Discord (Settings → Advanced) so you can right-click channels and copy IDs.

---

## Discord setup (do this first)

### 1. Create the application

1. [Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. **Bot** → **Reset Token** → copy into `.env` as `DISCORD_TOKEN`.
3. Enable **SERVER MEMBERS INTENT** under Privileged Gateway Intents → **Save**. Without this, the bot never sees joins.
4. Copy **Application ID** from **OAuth2 → General** for the invite link below.

### 2. Create roles and channels

- Create a **`Verified`** role (or another name — match `VERIFIED_ROLE_NAME` in `.env`).
- Create the channels from the table above.
- In **Server Settings → Roles**, drag **Verification Bot** **above** **Verified**. If the bot sits below Verified, role assignment fails every time.

### 3. Bot permissions

**Server role (Verification Bot)** — enable at minimum:

- View Channels  
- Send Messages  
- Embed Links  
- Manage Roles  
- Manage Channels  

**Private category** (if you use one): add **Verification Bot** with **View Channel**, **Send Messages**, **Embed Links**, and **Manage Channels** allowed.

**`#welcome-channel`**: bot needs **Send Messages** + **Embed Links** (the bot sets the rest on startup if `AUTO_SETUP_CHANNEL_PERMISSIONS=true`).

### 4. Invite the bot

Replace `YOUR_APP_ID`:

```
https://discord.com/oauth2/authorize?client_id=YOUR_APP_ID&permissions=268435520&scope=bot%20applications.commands
```

If permission toggles are greyed out (“managed by integration”), use this invite link again.

### 5. Invite link for members

When creating an invite, set the channel to **`#welcome-channel`**. Optional once gating works — new members only see welcome anyway — but it avoids confusion.

---

## Install and run

```powershell
cd discordBot
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

On Mac/Linux: `source venv/bin/activate` and `cp .env.example .env`.

Edit `.env` (no quotes around values):

```env
DISCORD_TOKEN=your_token_here
GUILD_ID=your_server_id
VERIFIED_ROLE_NAME=Verified

WELCOME_CHANNEL_ID=welcome_channel_id
LOG_CHANNEL_ID=log_channel_id
MEMBER_CHANNEL_ID=member_channel_id

VERIFY_COOLDOWN_SECONDS=10
VERIFICATION_TIMEOUT_MINUTES=30
DATABASE_PATH=data/verified_users.db

AUTO_SETUP_CHANNEL_PERMISSIONS=true
```

| Variable | Notes |
|----------|--------|
| `WELCOME_CHANNEL_ID` | Where the **Verify** panel lives. Required for a sane setup. |
| `LOG_CHANNEL_ID` | Staff logs. Should **not** be the same channel as welcome. |
| `MEMBER_CHANNEL_ID` | Optional channel unlocked after verify. |
| `AUTO_SETUP_CHANNEL_PERMISSIONS` | `true` by default. Set `false` if you set permissions manually. |
| `VERIFY_COOLDOWN_SECONDS` | `0` disables cooldown. |

Start the bot:

```powershell
python -m bot.main
```

### A healthy startup looks like this

```
Configured welcome channel #welcome-channel (@everyone view, bot can post)
Welcome channel: #welcome-channel (ID ...)
Configured log channel #verification (staff only)
Channel permission setup: 4 ok, 0 failed
Posted welcome panel with Verify button in #welcome-channel.
Bot is ready | Verification Bot#... | Guilds: 1
```

A pin warning is fine — the **Verify** button still works; pinning just needs **Manage Messages** on the bot role.

Leave the terminal open while the bot runs. **Ctrl+C** to stop.

---

## Project layout

```
discordBot/
├── bot/
│   ├── main.py              # Entry point: python -m bot.main
│   ├── client.py            # Bot class, cog loading
│   ├── config.py            # Reads .env
│   ├── cogs/
│   │   ├── events.py        # Join logging
│   │   └── verification.py  # Verify flow, permissions, panel
│   └── utils/
│       ├── channels.py      # Channel permission helpers
│       ├── database.py      # SQLite verified users
│       └── logger.py        # Log channel embeds
├── data/verified_users.db   # Created at runtime
├── .env.example
└── requirements.txt
```

---

## Testing

**Use a non-admin account.** Server owners and admins always see every channel — that is Discord, not the bot.

1. Join with a second account (or ask a friend).
2. Confirm only **`#welcome-channel`** is visible.
3. Click **Verify** on the bot’s **“Server verification”** message.
4. Pass the math question → **Verified** role appears.
5. Other channels should show up.
6. Click **Verify** again → “already verified”.
7. Check **`#verification`** (log channel) for **User Joined** / **User Verified** embeds.

---

## Troubleshooting

| Problem | What to check |
|---------|----------------|
| **PrivilegedIntentsRequired** on startup | Enable **Server Members Intent** in the Developer Portal. |
| **Role hierarchy issue** | Bot role must be **above** Verified in the role list. |
| **403 / Missing Permissions** on welcome channel | Bot needs **Send Messages** + **Embed Links** on `#welcome-channel` and the parent category. |
| **Channel permission setup: X ok, Y failed** | Give the bot **Manage Channels** on the failed channel + category. |
| **No Verify button** | Restart the bot after fixing send permissions; look for `Posted welcome panel` in the console. |
| **New member sees all channels** | Test with a non-admin account; confirm `AUTO_SETUP_CHANNEL_PERMISSIONS=true` and setup shows `0 failed`. |
| **“User Joined” where Verify should be** | `LOG_CHANNEL_ID` and `WELCOME_CHANNEL_ID` must be **different** channels. |
| **Bot online but silent** | Wrong channel IDs in `.env`, or missing **View Channels** on the bot role. |
| **Configuration error on startup** | `.env` missing required fields — compare with `.env.example`. |
| **ModuleNotFoundError** | Activate venv, `pip install -r requirements.txt`, run from project root with `python -m bot.main`. |
| **Broken venv** | Delete `venv/`, run `python -m venv venv` again. |

Never commit `.env` — it contains your bot token. Reset the token in the portal if it was exposed.

---

## Day-to-day

```powershell
cd E:\discordBot
.\venv\Scripts\Activate.ps1
python -m bot.main
```

---

## Extending the bot

Add a file under `bot/cogs/`, export an `async def setup(bot)` function, then register the module in `COG_EXTENSIONS` inside `client.py`.

Inside cogs you can use `bot.config`, `bot.db`, and `bot.discord_logger`.

---

## License

MIT — use it however you like.
