import threading
import time

from mods import api
from mods import logger
from mods import telegram


HISTORY_LIMIT = 15
HISTORY_WINDOW_MS = 89 * 24 * 3600 * 1000
CLOSE_RETRY_SECONDS = 5
CLOSE_RETRY_ATTEMPTS = 12
CLOSE_MATCH_WINDOW_MS = 5 * 60 * 1000
CLOSE_MATCH_PAGES = 3


def _queryWindow() -> tuple:
    now = int(time.time() * 1000)
    return now - HISTORY_WINDOW_MS, now


def loadRecent(account) -> None:
    startTs, endTs = _queryWindow()
    latestBySymbol = {}

    for income in api.getRealizedPnl(startTs, endTs):
        symbol = income.get("symbol", "")
        incomeTime = int(income.get("time", 0))
        if incomeTime > latestBySymbol.get(symbol, 0):
            latestBySymbol[symbol] = incomeTime

    closedPositions = []

    for symbol, latestTime in sorted(latestBySymbol.items(), key=lambda entry: entry[1], reverse=True):
        if len(closedPositions) >= HISTORY_LIMIT and latestTime < closedPositions[-1].closeTime:
            break

        for pageIndex in range(1, HISTORY_LIMIT + 1):
            closedPosition = api.getClosedPosition(symbol, startTs, endTs, pageIndex)

            if closedPosition is None:
                break

            if len(closedPositions) >= HISTORY_LIMIT and closedPosition.closeTime < closedPositions[-1].closeTime:
                break

            closedPositions.append(closedPosition)
            closedPositions.sort(key=lambda item: item.closeTime, reverse=True)
            closedPositions = closedPositions[:HISTORY_LIMIT]

    account.closedPositions = closedPositions


def onPositionClosed(account, position) -> None:
    detectedAt = int(time.time() * 1000)
    threading.Thread(target=_resolveClose, args=(account, position, detectedAt), daemon=True).start()


def _resolveClose(account, position, detectedAt: int) -> None:
    knownIds = {closedPosition.positionId for closedPosition in account.closedPositions}

    for _ in range(CLOSE_RETRY_ATTEMPTS):
        time.sleep(CLOSE_RETRY_SECONDS)

        try:
            closedPosition = _findClosed(position, detectedAt, knownIds)
        except Exception as exception:
            logger.error(f"Unable to read position history: {exception}")
            continue

        if closedPosition is not None:
            account.addClosedPosition(closedPosition, HISTORY_LIMIT)
            _notifyClose(closedPosition)
            return

    logger.error(f"Closed position not found in history: {position.symbol} {position.side}")


def _findClosed(position, detectedAt: int, knownIds: set):
    startTs, endTs = _queryWindow()

    for pageIndex in range(1, CLOSE_MATCH_PAGES + 1):
        closedPosition = api.getClosedPosition(position.symbol, startTs, endTs, pageIndex)

        if closedPosition is None or closedPosition.closeTime < detectedAt - CLOSE_MATCH_WINDOW_MS:
            return None

        if closedPosition.side == position.side and closedPosition.positionId not in knownIds:
            return closedPosition

    return None


def _notifyClose(closedPosition) -> None:
    icon = "\U0001F7E2" if closedPosition.netProfit >= 0 else "\U0001F534"
    roi = closedPosition.calculateRoi()
    message = f"{icon} Closed {closedPosition.symbol} {closedPosition.side} {closedPosition.leverage}X: {closedPosition.netProfit:+.2f} USDT ({roi:+.2f}%)"
    logger.info(message)
    telegram.sendMessage(message)
