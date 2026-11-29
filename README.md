# Steam Style Discord bot

[![GPLv3 License](https://img.shields.io/badge/License-GPL%20v3-yellow.svg)](https://opensource.org/license/gpl-3-0)
[![GitHub Sponsors](https://img.shields.io/github/sponsors/Steam-Style)](https://github.com/sponsors/Steam-Style)

This is the Discord bot for [Steam Style](https://steam.style). It finds Steam Points Shop items from any Discord server or DM, and posts new items to the Steam Style server's feed channels. Everything it shows comes from the public [Steam Style API](https://github.com/Steam-Style/api).

It's free to add to your own server or account. To get the new item feeds in your server without adding anything, follow the feed channels in the Steam Style server.

## Commands

| Command                           | What it does                                              |
| --------------------------------- | --------------------------------------------------------- |
| `/find <query> [type] [animated]` | Items that look like what you describe, like `rainy city` |
| `/item <link, ID or name>`        | One item, with its price, popularity and links            |
| `/new [type]`                     | The newest items                                          |
| `/popular [type]`                 | The most popular items, in the Points Shop's own order    |
| `/free`                           | Items you can get for free right now                      |

Items from games Steam marks as adult are never shown.

## Feeds

Every 15 minutes the bot asks the API for items found since it last looked, and posts them to up to three channels:

- **New items:** every new item.
- **Event items:** items from Steam's sales and events, which Steam files under their own apps of type `Config`.
- **Free items:** items that cost 0 points, with a link to claim each one.

Each feed gets one message per check, with one embed per game and a picture of its new items. Discord lets a channel publish only 10 messages an hour, so this keeps well under the limit even when many games release items at once. In announcement channels, messages are published so they reach the servers following the channel.

Only items released in the last 3 days are announced, so rebuilding the database doesn't announce old items again. What's been posted is kept in a small SQLite file, so nothing is posted twice and failed posts are tried again.

## Running

You need Docker with Docker Compose, and an app from the [Discord Developer Portal](https://discord.com/developers/applications).

```bash
git clone https://github.com/Steam-Style/discord.git
cd discord
docker compose up -d
```

Put the settings below in `.env` first. The bot listens on port 8000 inside its network, so put it behind a proxy with HTTPS, since Discord only sends commands to a public HTTPS address. On start it registers its commands, which can take a few minutes to show up in Discord. It also keeps a gateway connection open, only so Discord shows it as online with its status, since commands and feed posts both go over HTTP.

To run it without Docker, add `DATABASE_PATH=discord.sqlite3` to `.env` and run:

```bash
uv sync
uv run --env-file .env uvicorn main:app --app-dir src --port 8000
```

### Setting up the app on Discord

1. Copy the app's **Application ID** and **Public Key** from General Information, and the bot's **Token** from Bot.
2. Under Installation, turn on both Guild Install and User Install. For Guild Install, the `applications.commands` scope is enough.
3. To post the feeds, invite the bot to your server with the `bot` scope, and let it view, send messages, embed links and attach files in the feed channels.
4. Once the bot is running, set **Interactions Endpoint URL** under General Information to `https://<your address>/interactions`. Discord checks the address when you save it, so the bot has to be running first.

### Settings

Set these as environment variables.

| Variable                 | Default                   | What it's for                                                  |
| ------------------------ | ------------------------- | -------------------------------------------------------------- |
| `DISCORD_APPLICATION_ID` | required                  | The app's ID                                                   |
| `DISCORD_PUBLIC_KEY`     | required                  | The app's public key, to check that commands come from Discord |
| `DISCORD_BOT_TOKEN`      | required                  | The bot's token, to register commands and post the feeds       |
| `NEW_ITEMS_CHANNEL_ID`   | none                      | The channel for every new item, off when empty                 |
| `EVENT_ITEMS_CHANNEL_ID` | none                      | The channel for new items from Steam's sales and events        |
| `FREE_ITEMS_CHANNEL_ID`  | none                      | The channel for new free items                                 |
| `API_URL`                | `https://api.steam.style` | The Steam Style API                                            |
| `SITE_URL`               | `https://steam.style`     | Where links go                                                 |
| `DATABASE_PATH`          | `/data/discord.sqlite3`   | Where the feeds keep what they've posted                       |
| `FEED_INTERVAL_SECONDS`  | `900`                     | Time between checks for new items                              |
| `ANNOUNCE_WITHIN_DAYS`   | `3`                       | How recently an item has to be released to be announced        |

---

<div align="center">

[![GitHub Stars](https://img.shields.io/github/stars/Steam-Style/discord?style=social)](https://github.com/Steam-Style/discord/stargazers)
[![GitHub Sponsors](https://img.shields.io/github/sponsors/Steam-Style?style=social)](https://github.com/sponsors/Steam-Style)

Made with ❤️ by the Steam Style team

[Report an Issue](https://github.com/Steam-Style/discord/issues) • [Visit Steam Style](https://steam.style)

</div>
