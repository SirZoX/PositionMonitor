from dataclasses import dataclass, field
from datetime import date, datetime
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

    positionId: str = ""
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
    feeRate: float = 0.0
    lastUpdate: int = 0
    openTime: int = 0

    def positionKey(self) -> str:
        return f"{self.symbol}_{self.side}"


    def calculatePnl(self) -> float:
        # A LONG closes at the bid and a SHORT at the ask; until the first tick, trust BingX
        closePrice = self.bid if self.side == "LONG" else self.ask

        if closePrice <= 0:
            return self.unrealizedPnl - self.feesAt(self.markPrice)

        return self.pnlAt(closePrice)


    def pnlAt(self, price: float) -> float:
        direction = 1 if self.side == "LONG" else -1
        return (price - self.entryPrice) * self.quantity * direction - self.feesAt(price)


    def feesAt(self, price: float) -> float:
        # Opening fee already paid plus the one for closing at that price
        return (self.entryPrice + price) * self.quantity * self.feeRate


    def investment(self) -> float:
        return self.entryPrice * self.quantity / self.leverage if self.leverage else 0.0


    def calculateRoi(self) -> float:
        investment = self.investment()

        if investment == 0:
            return 0.0

        self.roi = self.calculatePnl() / investment * 100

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
class BalanceHistory:
    # None until the first sync with BingX anchors it to the real wallet balance
    startBalance: Optional[float] = None
    movements: list = field(default_factory=list)

    def currentBalance(self) -> Optional[float]:
        if self.startBalance is None:
            return None

        return self.startBalance + sum(movement["income"] for movement in self.movements)


    def balancePoints(self) -> list:
        if self.startBalance is None:
            return []

        balance = self.startBalance
        balanceByTime = {}

        # A close and its fee share the same time: keep only the balance after both
        for movement in self.movements:
            balance += movement["income"]
            balanceByTime[movement["time"]] = balance

        return list(balanceByTime.items())


    def dailyChanges(self) -> list:
        # Only finished days: each one holds its final result, right before the 00:00 reset
        today = date.today()
        changeByDay = {}

        for movement in self.movements:
            day = datetime.fromtimestamp(movement["time"] / 1000).date()

            # Deposits and withdrawals move the balance but are not a result
            if day < today and movement["type"] != "TRANSFER":
                changeByDay[day] = changeByDay.get(day, 0.0) + movement["income"]

        return list(changeByDay.items())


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
    balanceHistory: BalanceHistory = field(default_factory=BalanceHistory)
    greenTimes: dict = field(default_factory=dict)
    openOrders: list = field(default_factory=list)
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

            self.positions[position.positionKey()] = position

        # Orders are no longer polled, so new positions take their TP/SL from the last known open orders
        self.attachOrders()


    def setOrders(self, orders: list) -> None:
        self.openOrders = orders
        self.attachOrders()


    def attachOrders(self) -> None:
        for position in self.positions.values():
            position.takeProfitOrders = []
            position.stopLossOrders = []

        for order in self.openOrders:
            positionSide = order.positionSide

            if positionSide == "BOTH":
                # One-way mode TP/SL carry no position side: a SELL closes a LONG and a BUY closes a SHORT
                positionSide = "LONG" if order.side.upper() == "SELL" else "SHORT"

            positionKey = f"{order.symbol}_{positionSide}"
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
