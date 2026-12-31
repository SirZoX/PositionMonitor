import threading
import time
from email.utils import parsedate_to_datetime

import requests

from mods import logger
from mods.auth import BingXAuth
from mods.models import ClosedPosition
from mods.models import Order
from mods.models import Position


session = requests.Session()
auth = None
baseUrl = ""
timeout = 10

RATE_LIMIT_STATUSES = (418, 429)
RATE_LIMIT_CODE = 100410
HISTORY_PAGE_SIZE = 100
DEFAULT_BLOCK_SECONDS = {418: 300, 429: 60, RATE_LIMIT_CODE: 60}
MAX_BLOCK_SECONDS = 900

blockedUntil = 0.0
consecutiveLimits = 0
_rateLock = threading.Lock()


class RateLimitError(Exception):
    def __init__(self, retryAfter: float):
        super().__init__(f"BingX rate limit: REST paused for {retryAfter:.0f}s")
        self.retryAfter = retryAfter


def remainingBlock() -> float:
    return max(blockedUntil - time.time(), 0.0)


def _parseRetryAfter(value) -> float | None:
    if not value:
        return None

    try:
        return max(float(value), 0.0)
    except ValueError:
        pass

    try:
        return max(parsedate_to_datetime(value).timestamp() - time.time(), 0.0)
    except (TypeError, ValueError):
        return None


def _block(reason: int, retryAfter: float | None) -> None:
    global blockedUntil, consecutiveLimits

    with _rateLock:
        consecutiveLimits += 1

        if retryAfter is None:
            # No Retry-After: back off harder on every consecutive limit
            retryAfter = min(DEFAULT_BLOCK_SECONDS[reason] * 2 ** (consecutiveLimits - 1), MAX_BLOCK_SECONDS)

        blockedUntil = max(blockedUntil, time.time() + retryAfter)
        seconds = blockedUntil - time.time()

    logger.error(f"BingX rate limit ({reason}): REST paused for {seconds:.0f}s")
    raise RateLimitError(seconds)


def initApi(config: dict) -> None:
    global auth, baseUrl, timeout
    baseUrl = config["restUrl"]
    timeout = config["requestTimeout"]
    auth = BingXAuth(
        apiKey=config["apiKey"],
        secretKey=config["secretKey"],
        recvWindow=config["recvWindow"]
    )


def sendRequest(method: str, endpoint: str, params: dict | None = None) -> dict:
    global consecutiveLimits
    waitSeconds = remainingBlock()

    if waitSeconds > 0:
        raise RateLimitError(waitSeconds)

    queryString = auth.buildSignedQuery(params)
    url = f"{baseUrl}{endpoint}?{queryString}"
    response = session.request(
        method=method,
        url=url,
        headers=auth.getHeaders(),
        timeout=timeout
    )

    retryAfter = _parseRetryAfter(response.headers.get("Retry-After"))

    if response.status_code in RATE_LIMIT_STATUSES:
        _block(response.status_code, retryAfter)

    response.raise_for_status()

    if not response.text:
        # Some endpoints, like the listenKey keep-alive, answer 200 with an empty body
        consecutiveLimits = 0
        return {}

    payload = response.json()

    if not isinstance(payload, dict):
        raise Exception(f"Invalid response format: {payload}")

    code = payload.get("code")

    if str(code) == str(RATE_LIMIT_CODE):
        _block(RATE_LIMIT_CODE, retryAfter)

    consecutiveLimits = 0

    if code is not None and code not in (0, "0"):
        raise Exception(f'BingX API error {code}: {payload.get("msg")}')

    return payload


def getPositions() -> list:
    payload = sendRequest("GET", "/openApi/swap/v2/user/positions")
    positions = []
    for item in payload.get("data", []):
        quantity = abs(float(item.get("positionAmt", 0)))

        if quantity == 0:
            continue

        position = Position()
        position.positionId = str(item.get("positionId", ""))
        position.symbol = item.get("symbol", "")
        position.side = item.get("positionSide", "").upper()
        position.quantity = quantity
        position.entryPrice = float(item.get("avgPrice", 0))
        position.markPrice = float(item.get("markPrice", 0))
        position.margin = float(item.get("margin", 0))
        position.leverage = int(float(item.get("leverage", 1)))
        position.liquidationPrice = float(item.get("liquidationPrice", 0))
        position.unrealizedPnl = float(item.get("unrealizedProfit", 0))
        position.openTime = int(item.get("createTime", 0))
        
        positions.append(position)

    return positions


def closePosition(positionId: str) -> None:
    # Closes the whole position at market; needs the 'Perpetual Futures Trading' permission on the API key
    sendRequest("POST", "/openApi/swap/v1/trade/closePosition", {"positionId": positionId})


def getOrders() -> list:

    payload = sendRequest("GET", "/openApi/swap/v2/trade/openOrders")
    orders = []

    for item in payload.get("data", {}).get("orders", []):

        order = Order()
        order.orderId = str(item.get("orderId", ""))
        order.symbol = item.get("symbol", "")
        order.side = item.get("side", "")
        order.positionSide = item.get("positionSide", "").upper()
        order.type = item.get("type", "")
        order.status = item.get("status", "")
        order.price = float(item.get("price", 0))
        order.triggerPrice = float(item.get("stopPrice") or 0)
        order.quantity = float(item.get("origQty", 0))

        orders.append(order)

    return orders


def getIncome(startTime: int, endTime: int) -> list:
    # Every movement of the balance: realized PnL, fees, funding, liquidations and transfers
    payload = sendRequest("GET", "/openApi/swap/v2/user/income", {
        "startTime": startTime,
        "endTime": endTime,
        "limit": 1000
    })
    return payload.get("data") or []


def getPositionHistory(symbol: str, startTime: int, endTime: int) -> list:
    # v2 is updated as soon as the position closes; v1 lags up to an hour behind
    items = []
    pageIndex = 0

    # Newest first; a page that is not full is the last one
    while True:
        payload = sendRequest("GET", "/openApi/swap/v2/trade/positionHistory", {
            "symbol": symbol,
            "startTime": startTime,
            "endTime": endTime,
            "pageIndex": pageIndex,
            "pageSize": HISTORY_PAGE_SIZE
        })
        page = payload.get("data") or []
        items += page

        if len(page) < HISTORY_PAGE_SIZE:
            break

        pageIndex += 1

    closedPositions = []

    for item in items:
        if item.get("closeAllPositions") is False:
            # Closed only in part: it will come back once it is closed for good
            continue

        closedPosition = ClosedPosition()
        closedPosition.positionId = str(item.get("positionId", ""))
        closedPosition.symbol = item.get("symbol", "")
        closedPosition.side = item.get("positionSide", "").upper()
        closedPosition.leverage = int(float(item.get("leverage", 1)))
        closedPosition.entryPrice = float(item.get("avgPrice", 0))
        closedPosition.quantity = abs(float(item.get("positionAmt", 0)))
        closedPosition.netProfit = float(item.get("netProfit", 0))
        closedPosition.openTime = int(item.get("openTime", 0))
        closedPosition.closeTime = int(item.get("updateTime", 0))
        closedPositions.append(closedPosition)

    return closedPositions


def getBalance() -> list:
    payload = sendRequest("GET", "/openApi/swap/v3/user/balance")
    return payload.get("data", [])


def getExchangeInfo() -> dict:
    payload = sendRequest("GET", "/openApi/swap/v2/quote/contracts")
    exchangeInfo = {}
    for item in payload.get("data", []):
        exchangeInfo[item["symbol"]] = item

    return exchangeInfo


def createListenKey() -> str:
    payload = sendRequest("POST", "/openApi/user/auth/userDataStream")
    listenKey = payload.get("listenKey") or payload.get("data", {}).get("listenKey")

    if not listenKey:
        raise Exception(f"Failed to create listen key. Response: {payload}")

    return listenKey


def keepAliveListenKey(listenKey: str) -> None:
    sendRequest(
        "PUT",
        "/openApi/user/auth/userDataStream",
        {"listenKey": listenKey}
    )


def closeListenKey(listenKey: str) -> None:
    sendRequest(
        "DELETE",
        "/openApi/user/auth/userDataStream",
        {"listenKey": listenKey}
    )
