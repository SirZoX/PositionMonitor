import json
import os
import threading
import time

from mods import api
from mods import logger
from mods import telegram


HISTORY_LIMIT = 15
HISTORY_WINDOW_MS = 89 * 24 * 3600 * 1000
CLOSE_RETRY_SECONDS = 3
CLOSE_RETRY_ATTEMPTS = 10
CLOSE_MATCH_WINDOW_MS = 5 * 60 * 1000
NOTIFIED_FILE = "notified.json"
NOTIFIED_KEEP = 100

_notifiedIds = None
_notifyLock = threading.Lock()


def _queryWindow() -> tuple:
    now = int(time.time() * 1000)
    return now - HISTORY_WINDOW_MS, now


def _mergeRecent(current: list, fetched: list) -> list:
    byId = {closedPosition.positionId: closedPosition for closedPosition in current + fetched}
    return sorted(byId.values(), key=lambda item: item.closeTime, reverse=True)[:HISTORY_LIMIT]


def loadRecent(account) -> None:
    startTime, endTime = _queryWindow()
    latestBySymbol = {}

    for income in api.getRealizedPnl(startTime, endTime):
        symbol = income.get("symbol", "")
        incomeTime = int(income.get("time", 0))
        if incomeTime > latestBySymbol.get(symbol, 0):
            latestBySymbol[symbol] = incomeTime

    closedPositions = []

    for symbol, latestTime in sorted(latestBySymbol.items(), key=lambda entry: entry[1], reverse=True):
        if len(closedPositions) >= HISTORY_LIMIT and latestTime < closedPositions[-1].closeTime:
            break

        closedPositions = _mergeRecent(closedPositions, api.getPositionHistory(symbol, startTime, endTime))

    account.closedPositions = closedPositions


def onPositionClosed(account, position) -> None:
    detectedAt = int(time.time() * 1000)
    threading.Thread(target=_resolveClose, args=(account, position, detectedAt), daemon=True).start()


def _resolveClose(account, position, detectedAt: int) -> None:
    knownIds = {closedPosition.positionId for closedPosition in account.closedPositions}

    for _ in range(CLOSE_RETRY_ATTEMPTS):
        time.sleep(CLOSE_RETRY_SECONDS)

        try:
            startTime, endTime = _queryWindow()
            fetched = api.getPositionHistory(position.symbol, startTime, endTime)
        except Exception as exception:
            logger.error(f"Unable to read position history: {exception}")
            continue

        closedPosition = next((
            item for item in fetched
            if item.side == position.side and item.positionId not in knownIds and item.closeTime >= detectedAt - CLOSE_MATCH_WINDOW_MS
        ), None)

        if closedPosition is not None:
            account.closedPositions = _mergeRecent(account.closedPositions, fetched)
            _notifyClose(closedPosition)
            return

    logger.error(f"Closed position not found in history: {position.symbol} {position.side}")


def notifyPending(account) -> None:
    isFirstRun = not os.path.exists(NOTIFIED_FILE)
    claimed = _claimNotified(list(reversed(account.closedPositions)))

    if isFirstRun or not claimed:
        return

    _sendClosed(claimed)


def _notifyClose(closedPosition) -> None:
    if _claimNotified([closedPosition]):
        _sendClosed([closedPosition])


def _claimNotified(closedPositions: list) -> list:
    global _notifiedIds

    with _notifyLock:
        if _notifiedIds is None:
            _notifiedIds = []

            if os.path.exists(NOTIFIED_FILE):
                with open(NOTIFIED_FILE, "r", encoding="utf-8") as file:
                    _notifiedIds = json.load(file)

        claimed = [closedPosition for closedPosition in closedPositions if closedPosition.positionId not in _notifiedIds]

        if claimed:
            _notifiedIds = (_notifiedIds + [closedPosition.positionId for closedPosition in claimed])[-NOTIFIED_KEEP:]

            with open(NOTIFIED_FILE, "w", encoding="utf-8") as file:
                json.dump(_notifiedIds, file, indent=2)

        return claimed


def _sendClosed(closedPositions: list) -> None:
    lines = []

    for closedPosition in closedPositions:
        icon = "\U0001F7E2" if closedPosition.netProfit >= 0 else "\U0001F534"
        roi = closedPosition.calculateRoi()
        line = f"{icon} Closed {closedPosition.symbol} {closedPosition.side} {closedPosition.leverage}X: {closedPosition.netProfit:+.2f} USDT ({roi:+.2f}%)"
        logger.info(line)
        lines.append(line)

    telegram.sendMessage("\n".join(lines))
