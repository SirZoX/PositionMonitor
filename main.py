import json
import sys
import threading
import time

from PyQt6.QtWidgets import QApplication

from mods import alarms
from mods import api
from mods import history
from mods import logger
from mods import telegram
from mods.gui import PositionMonitorWindow
from mods.models import Account
from mods.websocket import PrivateWebSocket
from mods.websocket import PublicWebSocket


LISTEN_KEY_RENEW_SECONDS = 1800


# ---------------------------------------------------------------------------------------
# pyinstaller --onefile --icon=icon.ico main.py
# ---------------------------------------------------------------------------------------



def loadConfig() -> dict:
    with open("config.json", "r", encoding="utf-8") as file:
        return json.load(file)


def buildContractSizes(exchangeInfo: dict) -> dict:
    contractSizes = {}
    for symbol, item in exchangeInfo.items():
        size = float(item.get("size", 0) or 0)
        contractSizes[symbol] = size if size > 0 else 1.0
    return contractSizes


def applyContractSizes(positions: list, contractSizes: dict) -> None:
    for position in positions:
        position.contractSize = contractSizes.get(position.symbol, 1.0)


def onPositionRemoved(account: Account, position) -> None:
    alarms.removePosition(position.positionKey())
    history.onPositionClosed(account, position)


def runBackend(account: Account, window: PositionMonitorWindow) -> None:
    try:
        config = loadConfig()
    except FileNotFoundError:
        logger.error("config.json not found")
        window.showError("config.json not found.\n\nCopy config.example.json to config.json and fill in your API keys.")
        return
    except Exception as exception:
        logger.error(f"Invalid config.json: {exception}")
        window.showError(f"Invalid config.json:\n\n{exception}")
        return

    try:
        api.initApi(config)
        telegram.initTelegram(config)
        alarms.loadAlarms()
        alarms.startWorker()
        logger.info("Connecting to BingX...")
        exchangeInfo = api.getExchangeInfo()
        contractSizes = buildContractSizes(exchangeInfo)
        positions = api.getPositions()
        applyContractSizes(positions, contractSizes)
        account.setPositions(positions)
        account.setOrders(api.getOrders())
        account.balances = api.getBalance()
        listenKey = api.createListenKey()
    except Exception as exception:
        logger.error(f"Startup failed: {exception}")
        window.showError(f"Unable to connect to BingX:\n\n{exception}\n\nCheck apiKey / secretKey in config.json and your network connection.")
        return

    def onTicker(symbol: str, bid: float, ask: float, timestamp: int) -> None:
        account.updateTicker(symbol, bid, ask, timestamp)
        midPrice = (bid + ask) / 2
        for position in list(account.positions.values()):
            if position.symbol == symbol:
                alarms.checkAlarms(position, midPrice)

    publicWebsocket = PublicWebSocket(config, onTicker=onTicker)

    def refreshPositions() -> None:
        try:
            freshPositions = api.getPositions()
            applyContractSizes(freshPositions, contractSizes)
            account.setPositions(freshPositions)
            publicWebsocket.updateSubscriptions(account.getSymbols())
        except Exception as exception:
            logger.error(f"Unable to refresh positions: {exception}")

    def refreshOrders() -> None:
        try:
            account.setOrders(api.getOrders())
        except Exception as exception:
            logger.error(f"Unable to refresh orders: {exception}")

    try:
        history.loadRecent(account)
        history.notifyPending(account)
    except Exception as exception:
        logger.error(f"Unable to load closed positions history: {exception}")

    privateWebsocket = PrivateWebSocket(config, listenKey, onAccountUpdate=refreshPositions, onOrderUpdate=refreshOrders)
    privateWebsocket.start()
    publicWebsocket.start()

    try:
        publicWebsocket.waitForConnection()
    except Exception as exception:
        logger.error(f"{exception}")
        window.showError(f"Unable to connect to BingX websocket:\n\n{exception}\n\nPrices will not update until the connection is established.")

    publicWebsocket.updateSubscriptions(account.getSymbols())
    logger.info("Startup completed.")

    lastListenKeyRenew = time.time()
    lastPositionRefresh = time.time()
    lastOrdersRefresh = time.time()
    while True:
        now = time.time()
        if now - lastListenKeyRenew >= LISTEN_KEY_RENEW_SECONDS:
            try:
                api.keepAliveListenKey(listenKey)
            except Exception as exception:
                logger.error(f"Unable to renew ListenKey: {exception}")
            lastListenKeyRenew = now
        if now - lastPositionRefresh >= 2.0:
            refreshPositions()
            lastPositionRefresh = now
        if now - lastOrdersRefresh >= 3.0:
            refreshOrders()
            lastOrdersRefresh = now
        time.sleep(0.5)


def main() -> None:
    app = QApplication(sys.argv)
    account = Account()
    account.onPositionRemoved = lambda position: onPositionRemoved(account, position)
    window = PositionMonitorWindow(account)
    window.show()
    backendThread = threading.Thread(target=runBackend, args=(account, window), daemon=True)
    backendThread.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
