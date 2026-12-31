from bisect import bisect_right
from datetime import date, datetime, timedelta

from PyQt6.QtWidgets import QVBoxLayout, QWidget
import pyqtgraph as pg

from mods.models import BalanceHistory


BACKGROUND_COLOR = "#252525"
AXIS_COLOR = "#888888"
TEXT_COLOR = "#e0e0e0"
LINE_COLOR = "#3b82f6"
POSITIVE_COLOR = "#51cf66"
NEGATIVE_COLOR = "#ff6b6b"
BAR_WIDTH = 0.8
CHART_DAYS = 60


class DateAxis(pg.AxisItem):
    """Bottom axis whose values are day ordinals, with the time of day as the fraction."""

    def tickStrings(self, values, scale, spacing) -> list:
        return [date.fromordinal(int(value)).strftime("%d/%m") if value >= 1 and float(value).is_integer() else "" for value in values]


def toDayOrdinal(moment: datetime) -> float:
    return moment.toordinal() + (moment.hour * 3600 + moment.minute * 60 + moment.second) / 86400


class CursorPlot(pg.PlotWidget):
    """Plot with a vertical line that follows the mouse, showing the value under it."""

    def __init__(self, title: str, describeAt, bottomAxis: pg.AxisItem):
        super().__init__(background=BACKGROUND_COLOR, axisItems={"bottom": bottomAxis})
        # Receives the horizontal position and returns the text to show, or None where there is no data
        self.describeAt = describeAt
        self.setTitle(title, color=AXIS_COLOR, size="9pt")
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()

        for axisName in ("left", "bottom"):
            self.getAxis(axisName).setPen(AXIS_COLOR)
            self.getAxis(axisName).setTextPen(AXIS_COLOR)

        self.cursorLine = pg.InfiniteLine(angle=90, pen=TEXT_COLOR)
        self.cursorLabel = pg.TextItem(color=TEXT_COLOR, fill=BACKGROUND_COLOR)
        self.cursorLabel.setZValue(1)
        self.reset()
        self.scene().sigMouseMoved.connect(self.onMouseMoved)

    def reset(self) -> None:
        self.clear()
        self.addItem(self.cursorLine, ignoreBounds=True)
        self.addItem(self.cursorLabel, ignoreBounds=True)
        self.setCursorVisible(False)

    def setCursorVisible(self, isVisible: bool) -> None:
        self.cursorLine.setVisible(isVisible)
        self.cursorLabel.setVisible(isVisible)

    def onMouseMoved(self, scenePosition) -> None:
        viewBox = self.getViewBox()
        position = viewBox.mapSceneToView(scenePosition).x()
        text = self.describeAt(position) if viewBox.sceneBoundingRect().contains(scenePosition) else None

        if text is None:
            self.setCursorVisible(False)
            return

        (left, right), (_, top) = viewBox.viewRange()
        self.cursorLine.setPos(position)
        self.cursorLabel.setText(text)
        # The label goes on the side of the line with more room, so it never leaves the plot
        self.cursorLabel.setAnchor((1, 0) if position > (left + right) / 2 else (0, 0))
        self.cursorLabel.setPos(position, top)
        self.setCursorVisible(True)

    def leaveEvent(self, event) -> None:
        self.setCursorVisible(False)
        super().leaveEvent(event)


def addResultBars(plot: pg.PlotWidget, amounts: dict) -> None:
    """A bar per position of the horizontal axis, green or red, over a line at zero."""
    if not amounts:
        return

    colors = [NEGATIVE_COLOR if amount < 0 else POSITIVE_COLOR for amount in amounts.values()]
    plot.addItem(pg.BarGraphItem(x=list(amounts), height=list(amounts.values()), width=BAR_WIDTH, brushes=colors, pens=colors))
    plot.addItem(pg.InfiniteLine(pos=0, angle=0, pen=AXIS_COLOR))


class BalanceCharts(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.balanceDays = []
        self.balances = []
        self.changeByDay = {}
        self.balancePlot = CursorPlot("Balance (USDT)", self.describeBalance, DateAxis(orientation="bottom"))
        self.dailyPlot = CursorPlot("Daily balance change at 00:00 (USDT)", self.describeDaily, DateAxis(orientation="bottom"))
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.balancePlot)
        layout.addWidget(self.dailyPlot)
        self.setLayout(layout)

    def render(self, history: BalanceHistory) -> None:
        firstDay = date.today() - timedelta(days=CHART_DAYS)
        self.renderBalance(history.balancePoints(), firstDay)
        self.renderDaily(history.dailyChanges(), firstDay)

        # Same range in both, whatever data each one has: from half a day before the first bar to the end of today
        for plot in (self.balancePlot, self.dailyPlot):
            plot.setXRange(firstDay.toordinal() - 0.5, date.today().toordinal() + 1, padding=0)

    def renderBalance(self, points: list, firstDay: date) -> None:
        self.balancePlot.reset()
        self.balanceDays = [toDayOrdinal(datetime.fromtimestamp(timeMs / 1000)) for timeMs, _ in points]
        self.balances = [balance for _, balance in points]
        hiddenCount = bisect_right(self.balanceDays, firstDay.toordinal())

        if hiddenCount:
            # The last hidden balance is the one held when the visible period starts
            self.balanceDays = [firstDay.toordinal()] + self.balanceDays[hiddenCount:]
            self.balances = self.balances[hiddenCount - 1:]

        if points:
            # The balance stays flat between movements, so it is drawn as steps up to the present moment
            self.balancePlot.plot(self.balanceDays + [toDayOrdinal(datetime.now())], self.balances + self.balances[-1:], stepMode="right", pen=pg.mkPen(LINE_COLOR, width=2))

    def renderDaily(self, dailyChanges: list, firstDay: date) -> None:
        self.dailyPlot.reset()
        self.changeByDay = {day.toordinal(): change for day, change in dailyChanges}
        addResultBars(self.dailyPlot, {day: change for day, change in self.changeByDay.items() if day >= firstDay.toordinal()})

    def describeBalance(self, position: float) -> str | None:
        # Past the end of the line there is only the current balance
        position = min(position, toDayOrdinal(datetime.now()))
        index = bisect_right(self.balanceDays, position) - 1

        if index < 0:
            return None

        moment = datetime.fromordinal(int(position)) + timedelta(days=position % 1)
        return f"{moment:%d/%m/%Y %H:%M}  {self.balances[index]:.2f}"

    def describeDaily(self, position: float) -> str | None:
        # Each bar is centered on its day
        day = round(position)

        if not self.changeByDay or not min(self.changeByDay) <= day < date.today().toordinal():
            return None

        return f"{date.fromordinal(day):%d/%m/%Y}  {self.changeByDay.get(day, 0.0):+.2f}"
