import requests

from mods.auth import BingXAuth
from mods.models import ClosedPosition
from mods.models import Order
from mods.models import Position


session = requests.Session()
auth = None
baseUrl = ""
timeout = 10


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
    queryString = auth.buildSignedQuery(params)
    url = f"{baseUrl}{endpoint}?{queryString}"
    response = session.request(
        method=method,
        url=url,
        headers=auth.getHeaders(),
        timeout=timeout
    )

    response.raise_for_status()
    payload = response.json()

    if not isinstance(payload, dict):
        raise Exception(f"Invalid response format: {payload}")

    code = payload.get("code")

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
        position.symbol = item.get("symbol", "")
        position.side = item.get("positionSide", "").upper()
        position.quantity = quantity
        position.entryPrice = float(item.get("avgPrice", 0))
        position.markPrice = float(item.get("markPrice", 0))
        position.margin = float(item.get("margin", 0))
        position.leverage = int(float(item.get("leverage", 1)))
        position.liquidationPrice = float(item.get("liquidationPrice", 0))
        position.unrealizedPnl = float(item.get("unrealizedProfit", 0))
        
        positions.append(position)

    return positions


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


def getRealizedPnl(startTime: int, endTime: int) -> list:
    payload = sendRequest("GET", "/openApi/swap/v2/user/income", {
        "incomeType": "REALIZED_PNL",
        "startTime": startTime,
        "endTime": endTime,
        "limit": 1000
    })
    return payload.get("data") or []


def getClosedPosition(symbol: str, startTs: int, endTs: int, pageIndex: int):
    # BingX drops the newest (total % pageSize) entries on paged queries: pageSize=1 is the only exact paging
    payload = sendRequest("GET", "/openApi/swap/v1/trade/positionHistory", {
        "symbol": symbol,
        "startTs": startTs,
        "endTs": endTs,
        "pageIndex": pageIndex,
        "pageSize": 1
    })
    items = (payload.get("data") or {}).get("positionHistory") or []

    if not items:
        return None

    item = items[0]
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

    return closedPosition


def getFilledOrders(symbol: str, startTime: int, endTime: int) -> list:
    payload = sendRequest("GET", "/openApi/swap/v2/trade/allOrders", {
        "symbol": symbol,
        "startTime": startTime,
        "endTime": endTime,
        "limit": 1000
    })
    orders = (payload.get("data") or {}).get("orders") or []
    return [order for order in orders if float(order.get("executedQty") or 0) > 0]


def getFundingTotal(symbol: str, startTime: int, endTime: int) -> float:
    payload = sendRequest("GET", "/openApi/swap/v2/user/income", {
        "symbol": symbol,
        "incomeType": "FUNDING_FEE",
        "startTime": startTime,
        "endTime": endTime,
        "limit": 1000
    })
    return sum(float(item.get("income") or 0) for item in payload.get("data") or [])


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
