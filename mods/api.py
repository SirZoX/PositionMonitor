import requests

from mods.auth import BingXAuth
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
