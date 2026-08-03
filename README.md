# PosMon - Position Monitor

A real-time position monitoring application for BingX futures trading. Displays open positions with live price updates, P&L tracking, and take profit/stop loss levels.

## Features

- **Real-time Position Monitoring**: Live updates of open positions with bid/ask prices
- **P&L Tracking**: Real-time profit/loss calculations with ROI percentages
- **Take Profit & Stop Loss Display**: Shows TP/SL prices with calculated % impact considering leverage
- **Live Logging**: All events logged to UI with timestamps
- **Dark Theme UI**: Modern PyQt6 interface with clean, readable dark theme
- **Automatic Refresh**: Positions and orders refresh every 2-3 seconds
- **WebSocket Support**: Real-time data via BingX public and private WebSockets
- **Price Alarms**: Set custom price alarms per position, checked in real-time against live prices, with Telegram notifications

## Requirements

- Python 3.8+
- PyQt6
- websocket-client
- requests

## Installation

1. Clone the repository:
```bash
git clone https://github.com/SirZoX/PositionMonitor.git
cd PositionMonitor
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Configure your API credentials:
```bash
cp config.example.json config.json
```

Edit `config.json` and add your BingX API credentials:
```json
{
    "apiKey": "your_api_key_here",
    "secretKey": "your_secret_key_here",
    "restUrl": "https://open-api.bingx.com",
    "wsPublicUrl": "wss://open-api-ws.bingx.com/market",
    "wsPrivateUrl": "wss://open-api-ws.bingx.com/market",
    "recvWindow": 5000,
    "requestTimeout": 10,
    "printInterval": 1,
    "telegramToken": "your_telegram_bot_token_here",
    "telegramChatId": "your_telegram_chat_id_here"
}
```

## Usage

Run the application:
```bash
python main.py
```

## Building as Executable

To create a standalone `.exe` file:
```bash
pip install pyinstaller
pyinstaller --onefile --icon=icon.ico --windowed main.py
```

The executable will be available in the `dist/` folder.

## Project Structure

- `main.py` - Application entry point
- `mods/` - Application modules
  - `api.py` - BingX API integration
  - `gui.py` - PyQt6 user interface
  - `models.py` - Data models (Account, Position, Order)
  - `websocket.py` - WebSocket handlers for real-time data
  - `logger.py` - Logging system
  - `auth.py` - Authentication utilities
  - `alarms.py` - Price alarm management (persisted to `alarms.json`, background refresh worker)
  - `telegram.py` - Telegram notifications via Bot API

## Configuration

The `config.json` file contains:
- **apiKey/secretKey**: Your BingX API credentials (never commit these)
- **restUrl**: REST API endpoint
- **wsPublicUrl/wsPrivateUrl**: WebSocket endpoints
- **recvWindow**: Request time window in milliseconds
- **requestTimeout**: Request timeout in seconds
- **printInterval**: Logging interval
- **telegramToken/telegramChatId**: Telegram bot credentials for price alarm notifications (optional; leave empty to disable)

## Price Alarms

Click the bell icon in the Actions column of any position to set price alarms. Alarms are stored locally in `alarms.json` (git-ignored, per-position), reloaded automatically every 10 seconds by a background worker, and checked against live WebSocket prices. When a price is crossed, the alarm is flagged as **POSITIVE** or **NEGATIVE** based on position side and entry price, logged to the UI, and sent via Telegram if configured.

## Security

⚠️ **Never commit `config.json` with real credentials!**

The `.gitignore` file prevents `config.json` from being committed. Use `config.example.json` as a template and always keep real credentials local only.

## License

MIT
