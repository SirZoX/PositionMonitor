import json
import sys
import threading
import time

from PyQt6.QtWidgets import QApplication

from mods import alarms
from mods import api
from mods import balance
from mods import greentime
from mods import history
from mods import logger
from mods import sync
from mods import telegram
from mods.gui import PositionMonitorWindow
from mods.models import Account
from mods.websocket import PrivateWebSocket
from mods.websocket import PublicWebSocket


LISTEN_KEY_RENEW_SECONDS = 1800
# TP/SL edits made by hand do not reliably reach the private websocket, so open orders are polled while positions exist
ORDERS_POLL_SECONDS = 5
# BingX takes a moment to record the movements of a close after notifying it
BALANCE_DEBOUNCE_SECONDS = 5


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


def buildFeeRates(exchangeInfo: dict) -> dict:
    # Orders filled at market, TP/SL included, pay the taker fee
    return {symbol: float(item.get("takerFeeRate") or 0) for symbol, item in exchangeInfo.items()}


def applyContractInfo(positions: list, contractSizes: dict, feeRates: dict) -> None:
    for position in positions:
        position.contractSize = contractSizes.get(position.symbol, 1.0)
        position.feeRate = feeRates.get(position.symbol, 0.0)


def onPositionRemoved(account: Account, position) -> None:
    alarms.removePosition(position.positionKey())
    history.onPositionClosed(account, position)


def runBackend(account: Account, window: PositionMonitorWindow) -> None:
    for loadLocal in (balance.load, greentime.load, history.load):
        try:
            loadLocal(account)
        except Exception as exception:
            logger.error(f"Unable to load local data: {exception}")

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
        feeRates = buildFeeRates(exchangeInfo)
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
        window.priceSignal.emit(symbol)

    publicWebsocket = PublicWebSocket(config, onTicker=onTicker)
    accountLock = threading.Lock()

    def refreshPositions() -> None:
        freshPositions = api.getPositions()
        applyContractInfo(freshPositions, contractSizes, feeRates)
        with accountLock:
            account.setPositions(freshPositions)
        publicWebsocket.updateSubscriptions(account.getSymbols())

    def refreshOrders() -> None:
        freshOrders = api.getOrders()
        with accountLock:
            account.setOrders(freshOrders)

    positionsRefresher = sync.CoalescedRefresher("positions", refreshPositions)
    ordersRefresher = sync.CoalescedRefresher("orders", refreshOrders)
    balanceRefresher = sync.CoalescedRefresher("balance history", lambda: balance.sync(account), debounceSeconds=BALANCE_DEBOUNCE_SECONDS)
    initialLoadStarted = threading.Event()

    def onAccountUpdate() -> None:
        positionsRefresher.request()
        balanceRefresher.request()

    def onPrivateConnected() -> None:
        # The initial load covers the first connection; any later one may have missed events
        if initialLoadStarted.is_set():
            positionsRefresher.request()
            ordersRefresher.request()
            balanceRefresher.request()

    privateWebsocket = PrivateWebSocket(config, listenKey, onAccountUpdate=onAccountUpdate, onOrderUpdate=ordersRefresher.request, onConnected=onPrivateConnected)
    privateWebsocket.start()

    try:
        privateWebsocket.waitForConnection()
    except Exception as exception:
        logger.error(f"{exception}")

    try:
        initialLoadStarted.set()
        positions = api.getPositions()
        applyContractInfo(positions, contractSizes, feeRates)
        account.setPositions(positions)
        account.setOrders(api.getOrders())
        account.balances = api.getBalance()
    except Exception as exception:
        privateWebsocket.stop()
        logger.error(f"Startup failed: {exception}")
        window.showError(f"Unable to connect to BingX:\n\n{exception}\n\nCheck apiKey / secretKey in config.json and your network connection.")
        return

    try:
        balance.sync(account, isAnchoring=True)
    except Exception as exception:
        logger.error(f"Unable to update the balance history: {exception}")

    try:
        history.sync(account)
        history.notifyPending(account)
    except Exception as exception:
        logger.error(f"Unable to load closed positions history: {exception}")

    positionsRefresher.start()
    ordersRefresher.start()
    balanceRefresher.start()
    publicWebsocket.start()

    try:
        publicWebsocket.waitForConnection()
    except Exception as exception:
        logger.error(f"{exception}")
        window.showError(f"Unable to connect to BingX websocket:\n\n{exception}\n\nPrices will not update until the connection is established.")

    publicWebsocket.updateSubscriptions(account.getSymbols())
    logger.info("Startup completed.")

    fallbackPoller = sync.FallbackPoller(privateWebsocket.isHealthy, [positionsRefresher, ordersRefresher])
    lastListenKeyRenew = time.time()
    lastOrdersPoll = time.time()
    while True:
        now = time.time()
        if now - lastOrdersPoll >= ORDERS_POLL_SECONDS:
            if account.positions:
                ordersRefresher.request()
            lastOrdersPoll = now
        if now - lastListenKeyRenew >= LISTEN_KEY_RENEW_SECONDS:
            try:
                api.keepAliveListenKey(listenKey)
            except Exception as exception:
                logger.error(f"Unable to renew ListenKey: {exception}")
            lastListenKeyRenew = now
        fallbackPoller.tick(now)
        greentime.sample(account)
        time.sleep(1)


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
