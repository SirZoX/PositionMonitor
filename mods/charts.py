from datetime import date, datetime

from PyQt6.QtWidgets import QVBoxLayout, QWidget
import pyqtgraph as pg

from mods.models import BalanceHistory


BACKGROUND_COLOR = "#252525"
AXIS_COLOR = "#888888"
LINE_COLOR = "#3b82f6"
POSITIVE_COLOR = "#51cf66"
NEGATIVE_COLOR = "#ff6b6b"
BAR_WIDTH = 0.8


class DateAxis(pg.AxisItem):
    """Bottom axis whose values are day ordinals, with the time of day as the fraction."""

    def tickStrings(self, values, scale, spacing) -> list:
        return [date.fromordinal(int(value)).strftime("%d/%m") if value >= 1 and float(value).is_integer() else "" for value in values]


def toDayOrdinal(moment: datetime) -> float:
    return moment.toordinal() + (moment.hour * 3600 + moment.minute * 60 + moment.second) / 86400


class BalanceCharts(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.balancePlot = self.createPlot("Balance (USDT)")
        self.dailyPlot = self.createPlot("Daily balance change at 00:00 (USDT)")
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.balancePlot)
        layout.addWidget(self.dailyPlot)
        self.setLayout(layout)

    def createPlot(self, title: str) -> pg.PlotWidget:
        plot = pg.PlotWidget(background=BACKGROUND_COLOR, axisItems={"bottom": DateAxis(orientation="bottom")})
        plot.setTitle(title, color=AXIS_COLOR, size="9pt")
        plot.setMouseEnabled(x=False, y=False)
        plot.setMenuEnabled(False)
        plot.hideButtons()

        for axisName in ("left", "bottom"):
            plot.getAxis(axisName).setPen(AXIS_COLOR)
            plot.getAxis(axisName).setTextPen(AXIS_COLOR)

        return plot

    def render(self, history: BalanceHistory) -> None:
        self.renderBalance(history.balancePoints())
        self.renderDaily(history.dailyChanges())

    def renderBalance(self, points: list) -> None:
        self.balancePlot.clear()

        if not points:
            return

        days = [toDayOrdinal(datetime.fromtimestamp(timeMs / 1000)) for timeMs, _ in points]
        balances = [balance for _, balance in points]
        # The balance stays flat between movements, so it is drawn as steps up to the present moment
        self.balancePlot.plot(days + [toDayOrdinal(datetime.now())], balances + balances[-1:], stepMode="right", pen=pg.mkPen(LINE_COLOR, width=2))

    def renderDaily(self, dailyChanges: list) -> None:
        self.dailyPlot.clear()

        if not dailyChanges:
            return

        colors = [NEGATIVE_COLOR if change < 0 else POSITIVE_COLOR for _, change in dailyChanges]
        self.dailyPlot.addItem(pg.BarGraphItem(x=[day.toordinal() for day, _ in dailyChanges], height=[change for _, change in dailyChanges], width=BAR_WIDTH, brushes=colors, pens=colors))
        self.dailyPlot.addItem(pg.InfiniteLine(pos=0, angle=0, pen=AXIS_COLOR))
