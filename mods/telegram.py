import requests

from mods import logger

apiBaseUrl = ""
chatId = ""

def initTelegram(config: dict) -> None:
    global apiBaseUrl, chatId
    token = config.get("telegramToken", "")
    chatId = config.get("telegramChatId", "")
    if token:
        apiBaseUrl = f"https://api.telegram.org/bot{token}"

def sendMessage(message: str) -> None:
    if not apiBaseUrl or not chatId:
        return
    try:
        url = f"{apiBaseUrl}/sendMessage"
        data = {
            "chat_id": chatId,
            "text": message,
            "parse_mode": "Markdown"
        }
        requests.post(url, json=data, timeout=10)
    except Exception as exception:
        logger.error(f"Unable to send Telegram message: {exception}")
