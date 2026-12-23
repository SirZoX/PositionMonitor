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
HISTORY_REQUEST_SPACING_SECONDS = 0.25

_notifiedIds = None
_notifyLock = threading.Lock()
_pendingCloses = []
_pendingLock = threading.Lock()
_resolverRunning = False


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

    for index, (symbol, latestTime) in enumerate(sorted(latestBySymbol.items(), key=lambda entry: entry[1], reverse=True)):
        if len(closedPositions) >= HISTORY_LIMIT and latestTime < closedPositions[-1].closeTime:
            break

        if index:
            # One request per symbol: space them out instead of firing a burst
            time.sleep(HISTORY_REQUEST_SPACING_SECONDS)

        try:
            fetched = api.getPositionHistory(symbol, startTime, endTime)
        except api.RateLimitError:
            logger.error("Closed positions history incomplete: BingX rate limit reached.")
            break

        closedPositions = _mergeRecent(closedPositions, fetched)

    account.closedPositions = closedPositions


def onPositionClosed(account, position) -> None:
    global _resolverRunning
    knownIds = {closedPosition.positionId for closedPosition in account.closedPositions}

    with _pendingLock:
        _pendingCloses.append({"position": position, "detectedAt": int(time.time() * 1000), "knownIds": knownIds, "attempts": 0})

        if _resolverRunning:
            return

        _resolverRunning = True

    threading.Thread(target=_resolvePending, args=(account,), daemon=True).start()


def _resolvePending(account) -> None:
    # A single resolver polls each symbol once per round, however many of its positions closed together
    global _resolverRunning

    while True:
        time.sleep(CLOSE_RETRY_SECONDS)

        with _pendingLock:
            if not _pendingCloses:
                _resolverRunning = False
                return

            symbols = sorted({item["position"].symbol for item in _pendingCloses})

        for symbol in symbols:
            try:
                startTime, endTime = _queryWindow()
                fetched = api.getPositionHistory(symbol, startTime, endTime)
            except api.RateLimitError as exception:
                # Waiting out the limit does not use up any attempt
                time.sleep(max(exception.retryAfter, api.remainingBlock()))
                break
            except Exception as exception:
                logger.error(f"Unable to read position history: {exception}")
                fetched = None

            _matchPending(account, symbol, fetched)


def _matchPending(account, symbol: str, fetched: list | None) -> None:
    matched = []

    with _pendingLock:
        for item in [item for item in _pendingCloses if item["position"].symbol == symbol]:
            item["attempts"] += 1
            position = item["position"]
            closedPosition = next((
                closed for closed in fetched or []
                if closed.side == position.side
                and closed.positionId not in item["knownIds"]
                and closed.positionId not in {other.positionId for other in matched}
                and closed.closeTime >= item["detectedAt"] - CLOSE_MATCH_WINDOW_MS
            ), None)

            if closedPosition is not None:
                matched.append(closedPosition)
                _pendingCloses.remove(item)
            elif item["attempts"] >= CLOSE_RETRY_ATTEMPTS:
                logger.error(f"Closed position not found in history: {position.symbol} {position.side}")
                _pendingCloses.remove(item)

    if matched:
        account.closedPositions = _mergeRecent(account.closedPositions, fetched)

    for closedPosition in matched:
        _notifyClose(closedPosition)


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
