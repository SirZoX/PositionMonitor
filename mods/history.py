import threading
import time

from mods import api
from mods import logger
from mods import telegram
from mods.models import ClosedPosition


HISTORY_LIMIT = 15
HISTORY_WINDOW_MS = 89 * 24 * 3600 * 1000
CLOSE_RETRY_SECONDS = 3
CLOSE_RETRY_ATTEMPTS = 10
ORDERS_WINDOW_MS = 7 * 24 * 3600 * 1000 - 60000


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
    # positionHistory lags up to an hour behind, so the result is rebuilt from the filled orders
    for _ in range(CLOSE_RETRY_ATTEMPTS):
        time.sleep(CLOSE_RETRY_SECONDS)

        try:
            closedPosition = _buildClosed(position, detectedAt)
        except Exception as exception:
            logger.error(f"Unable to read closed position: {exception}")
            continue

        if closedPosition is not None:
            account.addClosedPosition(closedPosition, HISTORY_LIMIT)
            _notifyClose(closedPosition)
            return

    logger.error(f"Closed position not found in orders: {position.symbol} {position.side}")


def _buildClosed(position, detectedAt: int):
    orders = api.getFilledOrders(position.symbol, detectedAt - ORDERS_WINDOW_MS, detectedAt)
    orders = [order for order in orders if order.get("positionSide", "").upper() in ("BOTH", position.side)]
    orders.sort(key=lambda order: int(order.get("updateTime", 0)), reverse=True)
    positionOrders = []
    netQuantity = 0.0

    for order in orders:
        quantity = float(order.get("executedQty") or 0)
        netQuantity += quantity if order.get("side", "").upper() == "BUY" else -quantity
        positionOrders.append(order)

        if abs(netQuantity) < 1e-9:
            break
    else:
        return None

    if len(positionOrders) < 2:
        return None

    openingSide = "BUY" if position.side == "LONG" else "SELL"
    openingOrders = [order for order in positionOrders if order.get("side", "").upper() == openingSide]
    openedQuantity = sum(float(order.get("executedQty") or 0) for order in openingOrders)
    openedValue = sum(float(order.get("executedQty") or 0) * float(order.get("avgPrice") or 0) for order in openingOrders)
    openTime = int(positionOrders[-1].get("updateTime", 0))
    closeTime = int(positionOrders[0].get("updateTime", 0))
    tradesProfit = sum(float(order.get("profit") or 0) + float(order.get("commission") or 0) for order in positionOrders)

    closedPosition = ClosedPosition()
    closedPosition.positionId = str(positionOrders[-1].get("positionID", ""))
    closedPosition.symbol = position.symbol
    closedPosition.side = position.side
    closedPosition.leverage = int(float(str(positionOrders[-1].get("leverage") or position.leverage).rstrip("Xx")))
    closedPosition.entryPrice = openedValue / openedQuantity if openedQuantity else 0.0
    closedPosition.quantity = openedQuantity
    closedPosition.netProfit = tradesProfit + api.getFundingTotal(position.symbol, openTime, closeTime)
    closedPosition.openTime = openTime
    closedPosition.closeTime = closeTime
    return closedPosition


def _notifyClose(closedPosition) -> None:
    icon = "\U0001F7E2" if closedPosition.netProfit >= 0 else "\U0001F534"
    roi = closedPosition.calculateRoi()
    message = f"{icon} Closed {closedPosition.symbol} {closedPosition.side} {closedPosition.leverage}X: {closedPosition.netProfit:+.2f} USDT ({roi:+.2f}%)"
    logger.info(message)
    telegram.sendMessage(message)
