import json
import sys
import time

from PyQt6.QtWidgets import QApplication

from mods import api
from mods import logger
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


def main() -> None:
    config = loadConfig()
    api.initApi(config)
    account = Account()
    exchangeInfo = api.getExchangeInfo()
    contractSizes = buildContractSizes(exchangeInfo)
    positions = api.getPositions()
    applyContractSizes(positions, contractSizes)
    account.setPositions(positions)
    orders = api.getOrders()
    account.setOrders(orders)
    account.balances = api.getBalance()
    publicWebsocket = PublicWebSocket(
        config,
        onTicker=account.updateTicker
    )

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
            freshOrders = api.getOrders()
            account.setOrders(freshOrders)
        except Exception as exception:
            logger.info(f"Unable to refresh orders: {exception}")

    listenKey = api.createListenKey()

    privateWebsocket = PrivateWebSocket(
        config,
        listenKey,
        onAccountUpdate=refreshPositions,
        onOrderUpdate=refreshOrders
    )

    privateWebsocket.start()
    publicWebsocket.start()
    publicWebsocket.waitForConnection()
    publicWebsocket.updateSubscriptions(account.getSymbols())
    app = QApplication(sys.argv)
    window = PositionMonitorWindow(account)
    window.show()

    def refreshLoop() -> None:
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
                try:
                    freshPositions = api.getPositions()
                    applyContractSizes(freshPositions, contractSizes)
                    account.setPositions(freshPositions)
                except Exception as exception:
                    logger.error(f"Unable to refresh positions: {exception}")
                lastPositionRefresh = now
            if now - lastOrdersRefresh >= 3.0:
                try:
                    freshOrders = api.getOrders()
                    account.setOrders(freshOrders)
                except Exception as exception:
                    logger.error(f"Unable to refresh orders: {exception}")
                lastOrdersRefresh = now
            time.sleep(0.5)

    import threading
    refreshThread = threading.Thread(target=refreshLoop, daemon=True)
    refreshThread.start()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
