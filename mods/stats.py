from dataclasses import dataclass
from datetime import datetime


@dataclass
class Group:
    """Result of the closed positions that share a pair, a side, a day..."""

    trades: int = 0
    wins: int = 0
    netProfit: float = 0.0

    def add(self, closedPosition) -> None:
        self.trades += 1
        self.wins += closedPosition.netProfit >= 0
        self.netProfit += closedPosition.netProfit


    def winRate(self) -> float:
        return self.wins / self.trades * 100 if self.trades else 0.0


def groupBy(closedPositions: list, keyFn) -> dict:
    groups = {}

    for closedPosition in closedPositions:
        groups.setdefault(keyFn(closedPosition), Group()).add(closedPosition)

    return groups


def average(values: list) -> float:
    return sum(values) / len(values) if values else 0.0


class Stats:
    """Everything the Stats tab shows, worked out from the closed positions. The result always includes fees and funding."""

    def __init__(self, closedPositions: list):
        self.trades = sorted(closedPositions, key=lambda item: item.closeTime)
        self.winners = [item for item in self.trades if item.netProfit >= 0]
        self.losers = [item for item in self.trades if item.netProfit < 0]
        self.netProfit = sum(item.netProfit for item in self.trades)
        self.bySymbol = groupBy(self.trades, lambda item: item.symbol)
        self.bySide = groupBy(self.trades, lambda item: item.side)
        # A result belongs to the day of the close, as in Today PnL; habits are looked at by the time of the opening
        self.byDay = groupBy(self.trades, lambda item: datetime.fromtimestamp(item.closeTime / 1000).date())
        self.byWeekday = groupBy(self.trades, lambda item: datetime.fromtimestamp(item.openTime / 1000).weekday())
        self.byHour = groupBy(self.trades, lambda item: datetime.fromtimestamp(item.openTime / 1000).hour)


    def profitFactor(self) -> float | None:
        # USDT won for each USDT lost
        lost = -sum(item.netProfit for item in self.losers)
        return sum(item.netProfit for item in self.winners) / lost if lost else None


    def maxDrawdown(self) -> float:
        # Largest fall of the accumulated result from its highest point so far
        accumulated = peak = drawdown = 0.0

        for item in self.trades:
            accumulated += item.netProfit
            peak = max(peak, accumulated)
            drawdown = min(drawdown, accumulated - peak)

        return drawdown


    def longestStreak(self, isWinning: bool) -> int:
        longest = current = 0

        for item in self.trades:
            current = current + 1 if (item.netProfit >= 0) == isWinning else 0
            longest = max(longest, current)

        return longest
