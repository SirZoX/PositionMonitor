import json
import os
import threading
import time
from dataclasses import asdict

from mods import api
from mods import logger
from mods import storage
from mods import telegram
from mods.models import ClosedPosition


HISTORY_FILE = "history.json"
RECENT_LIMIT = 15
CLOSING_TYPES = ("REALIZED_PNL", "INSURANCE_CLEAR", "ADL")
# The movement of a close and the closed position differ in up to one second
CLOSE_TIME_MARGIN_MS = 5000
HISTORY_WINDOW_MS = 89 * 24 * 3600 * 1000
CLOSE_RETRY_SECONDS = 3
CLOSE_RETRY_ATTEMPTS = 10
# BingX rounds the opening time of a closed position to seconds
OPEN_TIME_MARGIN_MS = 2000
NOTIFIED_FILE = "notified.json"
NOTIFIED_KEEP = 100
HISTORY_REQUEST_SPACING_SECONDS = 0.25

_notifiedIds = None
_notifyLock = threading.Lock()
_storeLock = threading.Lock()
_pendingCloses = []
_pendingLock = threading.Lock()
_resolverRunning = False


def _queryWindow() -> tuple:
    now = int(time.time() * 1000)
    return now - HISTORY_WINDOW_MS, now


def load(account) -> None:
    account.closedPositions = storage.loadJson(HISTORY_FILE, lambda data: [ClosedPosition(**item) for item in data]) or []


def _store(account, fetched: list) -> None:
    # The resolver of closes and the periodic sync store from different threads
    with _storeLock:
        byId = {closedPosition.positionId: closedPosition for closedPosition in account.closedPositions + fetched}
        account.closedPositions = sorted(byId.values(), key=lambda item: item.closeTime, reverse=True)

        try:
            storage.saveJson(HISTORY_FILE, [asdict(closedPosition) for closedPosition in account.closedPositions])
        except OSError as exception:
            logger.error(f"Unable to save {HISTORY_FILE}: {exception}")


def _findOutdatedSymbols(account, startTime: int) -> list:
    # Symbols whose last close in the local movements is not in the stored history yet, latest first
    storedBySymbol = {}
    latestBySymbol = {}

    for closedPosition in account.closedPositions:
        storedBySymbol[closedPosition.symbol] = max(closedPosition.closeTime, storedBySymbol.get(closedPosition.symbol, 0))

    for movement in account.balanceHistory.movements:
        if movement["type"] in CLOSING_TYPES:
            latestBySymbol[movement["symbol"]] = max(movement["time"], latestBySymbol.get(movement["symbol"], 0))

    outdated = [symbol for symbol, latestTime in latestBySymbol.items() if latestTime > max(storedBySymbol.get(symbol, 0) + CLOSE_TIME_MARGIN_MS, startTime)]
    return sorted(outdated, key=latestBySymbol.get, reverse=True)


def sync(account) -> None:
    """Adds to the local history the positions closed since the last time, asking BingX only for the symbols that need it."""
    startTime, endTime = _queryWindow()

    for index, symbol in enumerate(_findOutdatedSymbols(account, startTime)):
        if index:
            # One request per symbol: space them out instead of firing a burst
            time.sleep(HISTORY_REQUEST_SPACING_SECONDS)

        try:
            fetched = api.getPositionHistory(symbol, startTime, endTime)
        except api.RateLimitError:
            logger.error("Closed positions history incomplete: BingX rate limit reached.")
            break

        _store(account, fetched)


def onPositionClosed(account, position) -> None:
    global _resolverRunning

    with _pendingLock:
        _pendingCloses.append({"position": position, "attempts": 0})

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
                and abs(closed.openTime - position.openTime) < OPEN_TIME_MARGIN_MS
            ), None)

            if closedPosition is not None:
                matched.append(closedPosition)
                _pendingCloses.remove(item)
            elif item["attempts"] >= CLOSE_RETRY_ATTEMPTS:
                logger.error(f"Closed position not found in history: {position.symbol} {position.side}")
                _pendingCloses.remove(item)

    if matched:
        _store(account, fetched)

    for closedPosition in matched:
        _notifyClose(closedPosition)


def notifyPending(account) -> None:
    isFirstRun = not os.path.exists(NOTIFIED_FILE)
    # Only the recent ones: notified.json forgets the oldest ids and they would be sent again
    claimed = _claimNotified(list(reversed(account.closedPositions[:RECENT_LIMIT])))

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

        # The first run leaves the file behind even with nothing to claim, so the next close is not taken for an old one
        if claimed or not os.path.exists(NOTIFIED_FILE):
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
