from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class Order:

    orderId: str = ""
    symbol: str = ""
    side: str = ""
    positionSide: str = ""
    type: str = ""
    status: str = ""
    price: float = 0.0
    triggerPrice: float = 0.0
    quantity: float = 0.0

    def isTakeProfit(self) -> bool:
        return "TAKE_PROFIT" in self.type.upper()

    def isStopLoss(self) -> bool:
        return "STOP" in self.type.upper()


@dataclass
class Position:

    symbol: str = ""
    side: str = ""
    quantity: float = 0.0
    entryPrice: float = 0.0
    markPrice: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    margin: float = 0.0
    leverage: int = 1
    liquidationPrice: float = 0.0
    unrealizedPnl: float = 0.0
    roi: float = 0.0
    takeProfitOrders: list = field(default_factory=list)
    stopLossOrders: list = field(default_factory=list)
    contractSize: float = 1.0
    lastUpdate: int = 0

    def positionKey(self) -> str:
        return f"{self.symbol}_{self.side}"


    def calculatePnl(self) -> float:
        return self.unrealizedPnl


    def calculateRoi(self) -> float:

        if self.margin == 0:
            return 0.0

        self.roi = self.unrealizedPnl / self.margin * 100

        return self.roi


@dataclass
class ClosedPosition:
    positionId: str = ""
    symbol: str = ""
    side: str = ""
    leverage: int = 1
    entryPrice: float = 0.0
    quantity: float = 0.0
    netProfit: float = 0.0
    openTime: int = 0
    closeTime: int = 0

    def calculateRoi(self) -> float:
        investment = self.entryPrice * self.quantity / self.leverage if self.leverage else 0.0

        if investment == 0:
            return 0.0

        return self.netProfit / investment * 100


@dataclass
class Ticker:
    symbol: str = ""
    bid: float = 0.0
    ask: float = 0.0
    lastUpdate: int = 0


@dataclass
class Account:
    positions: dict = field(default_factory=dict)
    tickers: dict = field(default_factory=dict)
    balances: list = field(default_factory=list)
    closedPositions: list = field(default_factory=list)
    onPositionRemoved: Optional[Callable[[Position], None]] = None

    def addPosition(self, position: Position) -> None:
        self.positions[position.positionKey()] = position


    def removePosition(self, positionKey: str) -> None:
        if positionKey in self.positions:
            del self.positions[positionKey]


    def getPosition(self, positionKey: str):
       return self.positions.get(positionKey)


    def getSymbols(self) -> list:
        return sorted({position.symbol for position in self.positions.values()})


    def setPositions(self, positions: list) -> None:
        newKeys = {position.positionKey() for position in positions}

        for existingKey in list(self.positions.keys()):

            if existingKey not in newKeys:
                removedPosition = self.positions.pop(existingKey)

                if self.onPositionRemoved is not None:
                    self.onPositionRemoved(removedPosition)

        for position in positions:
            existing = self.positions.get(position.positionKey())

            if existing is not None:
                position.bid = existing.bid
                position.ask = existing.ask
                position.lastUpdate = existing.lastUpdate
                position.takeProfitOrders = existing.takeProfitOrders
                position.stopLossOrders = existing.stopLossOrders

            self.positions[position.positionKey()] = position


    def addClosedPosition(self, closedPosition: ClosedPosition, limit: int) -> None:
        self.closedPositions = ([closedPosition] + self.closedPositions)[:limit]


    def setOrders(self, orders: list) -> None:
        for position in self.positions.values():
            position.takeProfitOrders = []
            position.stopLossOrders = []

        for order in orders:
            positionKey = f"{order.symbol}_{order.positionSide}"
            position = self.positions.get(positionKey)

            if position is None:
                continue

            if order.isTakeProfit():
                position.takeProfitOrders.append(order)

            elif order.isStopLoss():
                position.stopLossOrders.append(order)

    def updateTicker(self, symbol: str, bid: float, ask: float, timestamp: int) -> None:
        ticker = self.tickers.get(symbol)

        if ticker is None:
            ticker = Ticker(symbol=symbol)
            self.tickers[symbol] = ticker

        ticker.bid = bid
        ticker.ask = ask
        ticker.lastUpdate = timestamp

        for position in self.positions.values():
            if position.symbol != symbol:
                continue

            position.bid = bid
            position.ask = ask
            position.lastUpdate = timestamp

            position.calculatePnl()
            position.calculateRoi()
