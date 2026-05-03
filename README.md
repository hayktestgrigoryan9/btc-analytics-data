# Bitcoin Trading Information Bot

A Python application that aggregates Bitcoin market data from **Binance**,
**ByBit**, and **Coinalyze** (as a fallback) and posts a technical, data-focused
report to a Telegram channel four times per day via GitHub Actions.

## Features

The report includes:

- Aggregated **funding rates** (average across exchanges + sentiment)
- 24-hour **volume** comparison with prior day (with spike detection)
- Aggregated **open interest** and 24h change
- Aggregated **liquidations** (longs vs shorts)
- Aggregated **long / short ratio**
- **RSI(14)** and **MACD(12, 26, 9)** on 1h, 4h, and 1d timeframes
- Bullish / bearish **RSI and MACD divergence** detection

All data is fetched from public, no-subscription endpoints. Coinalyze
requires a free API key but does not require any paid plan.

## Data sources & fallback strategy

For each metric the bot follows this priority order:

| Metric              | Source priority                                        |
|---------------------|--------------------------------------------------------|
| Funding rate        | Binance → ByBit → Coinalyze                            |
| Open interest       | Binance + ByBit (combined) → Coinalyze                 |
| Volume              | Binance → ByBit → Coinalyze                            |
| Long / short ratio  | ByBit + Binance (averaged) → Coinalyze                 |
| **Liquidations**    | **Coinalyze (primary)** — exchange endpoints are unreliable |
| Klines (RSI / MACD) | Binance → ByBit → Coinalyze                            |

If a request fails for any reason (network, rate-limit, geo-block, missing
data), the bot transparently falls back to the next source. Failures are
logged and surfaced in a "NOTES" section at the bottom of the report.

## Project layout

```
.
├── .github/workflows/scheduled-report.yml   # GitHub Actions cron schedule
├── src/
│   ├── main.py                              # Entry point (python -m src.main)
│   ├── aggregator.py                        # Orchestration + fallback logic
│   ├── data_collectors/
│   │   ├── binance_client.py
│   │   ├── bybit_client.py
│   │   └── coinalyze_client.py
│   ├── analyzers/
│   │   ├── technical_indicators.py          # RSI, MACD
│   │   └── divergence_detector.py
│   ├── formatters/
│   │   ├── telegram_formatter.py            # HTML report renderer
│   │   └── telegram_sender.py               # Telegram Bot API caller
│   └── utils/
│       ├── config.py
│       ├── http.py                          # Retry wrapper around requests
│       └── models.py                        # Dataclasses
├── requirements.txt
├── .env.example
└── README.md
```

## Setup

### 1. Clone and install

```bash
git clone <your-fork-url>
cd information-bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Create a Telegram bot

1. Open Telegram and message [`@BotFather`](https://t.me/BotFather).
2. Run `/newbot` and follow the prompts. Save the **bot token**.
3. Create a new channel (or use an existing one) and add the bot as an admin
   so it can post messages.
4. Get the channel/chat ID. The easiest way:
   - Forward any message from the channel to [`@userinfobot`](https://t.me/userinfobot).
   - For public channels you can also use `@channel_username`.
   - Channel IDs typically look like `-1001234567890`.

### 3. (Optional but recommended) Get a Coinalyze API key

1. Sign up at [coinalyze.net](https://coinalyze.net/).
2. Generate an API key in your account settings.
3. The free tier allows 40 calls per minute — far more than the bot needs.

> Without `COINALYZE_API_KEY`, liquidation data will be unavailable and there
> will be no fallback when Binance/ByBit are unreachable.

### 4. Configure environment variables

Copy `.env.example` to `.env` and fill in the values:

```bash
cp .env.example .env
$EDITOR .env
```

```env
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
TELEGRAM_CHAT_ID=-1001234567890
COINALYZE_API_KEY=your_api_key_here
```

## Local usage

Build and print the report without sending anything to Telegram:

```bash
python -m src.main --dry-run --verbose
```

Send a real report to your Telegram chat:

```bash
python -m src.main
```

## GitHub Actions deployment

The workflow at `.github/workflows/scheduled-report.yml` runs the bot
**four times per day at 04:00, 08:00, 12:00, and 16:00 UTC**. It can also be
triggered manually from the **Actions** tab using "Run workflow".

### Required GitHub Secrets

In your repository, go to **Settings → Secrets and variables → Actions** and
add:

| Secret name           | Required | Description                          |
|-----------------------|----------|--------------------------------------|
| `TELEGRAM_BOT_TOKEN`  | yes      | Token from @BotFather                |
| `TELEGRAM_CHAT_ID`    | yes      | Target chat or channel ID            |
| `COINALYZE_API_KEY`   | optional | Enables liquidations + fallbacks     |

After pushing the repo, the schedule will start running automatically. To test
immediately, open the **Actions** tab → **Bitcoin Market Report** workflow →
**Run workflow**. Optionally pick `dry_run = true` to preview the message in
the workflow logs without posting.

> GitHub Actions cron schedules can be delayed by 5–30 minutes during periods
> of high load. Plan for the report to land "around" the scheduled times,
> not exactly on them.

## Configuration knobs

The defaults are conservative and should be fine for most users. To change
them, edit [`src/utils/config.py`](src/utils/config.py):

- `symbol` — defaults to `BTCUSDT`.
- `coinalyze_symbol` — defaults to `BTCUSDT_PERP.A` (aggregated across exchanges).
- `request_timeout_seconds` — HTTP timeout per request.
- `max_retries` — number of retries before giving up on a single endpoint.

The volume-spike threshold (default `+25%` vs prior day) lives in
[`src/formatters/telegram_formatter.py`](src/formatters/telegram_formatter.py)
as `VOLUME_SPIKE_THRESHOLD_PCT`.

## Troubleshooting

- **"TELEGRAM_BOT_TOKEN is required"** — set the env var or create a `.env`
  file. In CI, configure repository secrets.
- **"Bad Request: chat not found"** — make sure the bot has been added to
  the channel as an administrator and that `TELEGRAM_CHAT_ID` is the channel's
  ID (often a negative number for channels).
- **Liquidations show "Not available"** — set `COINALYZE_API_KEY`. Exchange
  liquidation endpoints are unreliable, so Coinalyze is the only practical
  source.
- **HTTP 451 from Binance** — Binance geo-blocks some endpoints (notably
  `forceOrders`). The bot handles this by falling back to other sources.
- **Schedule didn't fire** — GitHub Actions cron has a 5-minute minimum
  granularity and may be delayed during peak load. Check the Actions tab.

## License

MIT — do whatever you want, no warranty.
