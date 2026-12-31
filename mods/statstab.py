from datetime import date, datetime, time, timedelta

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDateEdit, QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget
import pyqtgraph as pg

from mods.charts import AXIS_COLOR, BACKGROUND_COLOR, CHART_DAYS, LINE_COLOR, NEGATIVE_COLOR, POSITIVE_COLOR, TEXT_COLOR
from mods.charts import CursorPlot, addResultBars
from mods.formats import formatDuration
from mods.stats import Group, Stats, average


WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = [f"{hour:02d}" for hour in range(24)]
FIGURE_COLUMNS = 5
FIGURE_ROWS = 4


def formatSymbol(symbol: str) -> str:
    return symbol.replace("-USDT", "")


def buildFigures(stats: Stats) -> list:
    """Title, text and, only when the figure is a result, the amount that gives it its color."""
    if not stats.trades:
        return []

    count = len(stats.trades)
    perTrade, perDay = stats.netProfit / count, stats.netProfit / len(stats.byDay)
    averageWin, averageLoss = average([item.netProfit for item in stats.winners]), average([item.netProfit for item in stats.losers])
    profitFactor = stats.profitFactor()
    best, worst = max(stats.trades, key=lambda item: item.netProfit), min(stats.trades, key=lambda item: item.netProfit)
    bestDay, worstDay = max(stats.byDay, key=lambda day: stats.byDay[day].netProfit), min(stats.byDay, key=lambda day: stats.byDay[day].netProfit)
    bestDayProfit, worstDayProfit = stats.byDay[bestDay].netProfit, stats.byDay[worstDay].netProfit
    drawdown = stats.maxDrawdown()
    winDuration, lossDuration = (average([item.closeTime - item.openTime for item in items]) for items in (stats.winners, stats.losers))
    figures = [
        ("Total PnL", f"{stats.netProfit:+.2f} USDT", stats.netProfit),
        ("Winning trades", f"{len(stats.winners) / count * 100:.1f}% ({len(stats.winners)})", None),
        ("Losing trades", f"{len(stats.losers) / count * 100:.1f}% ({len(stats.losers)})", None),
        ("Trades", f"{count}", None),
        ("Days with trades", f"{len(stats.byDay)}", None),
        ("Average per trade", f"{perTrade:+.2f} USDT", perTrade),
        ("Average win", f"{averageWin:+.2f} USDT", averageWin),
        ("Average loss", f"{averageLoss:+.2f} USDT", averageLoss),
        ("Average per day with trades", f"{perDay:+.2f} USDT", perDay),
        ("Profit factor (won / lost)", "-" if profitFactor is None else f"{profitFactor:.2f}", None),
        ("Best trade", f"{best.netProfit:+.2f} ({formatSymbol(best.symbol)})", best.netProfit),
        ("Worst trade", f"{worst.netProfit:+.2f} ({formatSymbol(worst.symbol)})", worst.netProfit),
        ("Best day", f"{bestDayProfit:+.2f} ({bestDay:%d/%m/%Y})", bestDayProfit),
        ("Worst day", f"{worstDayProfit:+.2f} ({worstDay:%d/%m/%Y})", worstDayProfit),
        ("Max drawdown", f"{drawdown:.2f} USDT", drawdown)
    ]

    for side in ("LONG", "SHORT"):
        group = stats.bySide.get(side, Group())
        figures.append((f"{side}: {group.trades} trades, {group.winRate():.1f}% winning", f"{group.netProfit:+.2f} USDT", group.netProfit))

    figures += [
        ("Longest streak, winning / losing", f"{stats.longestStreak(True)} / {stats.longestStreak(False)}", None),
        ("Average duration, winning", formatDuration(winDuration), None),
        ("Average duration, losing", formatDuration(lossDuration), None)
    ]
    return figures


class PairBars(QWidget):
    """A horizontal bar per pair with its value next to it, scrollable because there can be a hundred pairs."""

    ROW_HEIGHT = 20
    BAR_THICKNESS = 0.7
    # Room left at the end of the longest bar for its value
    LABEL_PIXELS = 70

    def __init__(self, title: str):
        super().__init__()
        self.lowest = self.highest = 0.0
        titleLabel = QLabel(title)
        titleLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.plot = pg.PlotWidget(background=BACKGROUND_COLOR)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.hideAxis("bottom")
        self.plot.invertY(True)
        self.plot.getAxis("left").setPen(AXIS_COLOR)
        self.plot.getAxis("left").setTextPen(TEXT_COLOR)
        self.plot.getAxis("left").setStyle(tickLength=0)
        # Nothing to click in it: the mouse wheel goes straight to the scroll area
        self.plot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.plot.getViewBox().sigResized.connect(self.fitWidth)
        scrollArea = QScrollArea()
        scrollArea.setFrameShape(QFrame.Shape.NoFrame)
        scrollArea.setStyleSheet(f"QScrollArea {{ background-color: {BACKGROUND_COLOR}; }}")
        scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scrollArea.setAlignment(Qt.AlignmentFlag.AlignTop)
        scrollArea.setWidgetResizable(True)
        scrollArea.setWidget(self.plot)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(titleLabel)
        layout.addWidget(scrollArea)
        self.setLayout(layout)

    def render(self, bars: list) -> None:
        """Each bar is its pair, value, label and color, already in order."""
        self.plot.clear()
        self.plot.setFixedHeight(max(len(bars), 1) * self.ROW_HEIGHT)
        self.plot.getAxis("left").setTicks([[(row, formatSymbol(symbol)) for row, (symbol, _, _, _) in enumerate(bars)]])

        if not bars:
            return

        values = [value for _, value, _, _ in bars]
        colors = [color for _, _, _, color in bars]
        self.plot.addItem(pg.BarGraphItem(x0=[min(value, 0) for value in values], width=[abs(value) for value in values], y=list(range(len(bars))), height=self.BAR_THICKNESS, brushes=colors, pens=colors))

        for row, (_, value, label, _) in enumerate(bars):
            labelItem = pg.TextItem(label, color=TEXT_COLOR, anchor=(1, 0.5) if value < 0 else (0, 0.5))
            labelItem.setPos(value, row)
            self.plot.addItem(labelItem, ignoreBounds=True)

        self.lowest, self.highest = min(values + [0]), max(values + [0])
        self.fitWidth()
        self.plot.setYRange(-0.5, len(bars) - 0.5, padding=0)

    def fitWidth(self) -> None:
        # The labels keep their size in pixels, so the room they need depends on the width of the plot
        leftPixels = self.LABEL_PIXELS if self.lowest < 0 else 0
        barPixels = max(self.plot.getViewBox().width() - leftPixels - self.LABEL_PIXELS, 1)
        unitsPerPixel = ((self.highest - self.lowest) or 1) / barPixels
        self.plot.setXRange(self.lowest - leftPixels * unitsPerPixel, self.highest + self.LABEL_PIXELS * unitsPerPixel, padding=0)


class ResultPlot(CursorPlot):
    """A vertical bar with the result of each slot of time; the cursor also tells how many trades are behind it."""

    def __init__(self, title: str, slotNames: list):
        bottomAxis = pg.AxisItem(orientation="bottom")
        bottomAxis.setTicks([list(enumerate(slotNames))])
        super().__init__(title, self.describeSlot, bottomAxis)
        self.slotNames = slotNames
        self.groups = {}

    def render(self, groups: dict) -> None:
        self.reset()
        self.groups = groups
        addResultBars(self, {slot: group.netProfit for slot, group in groups.items()})
        self.setXRange(-0.5, len(self.slotNames) - 0.5, padding=0)

    def describeSlot(self, position: float) -> str | None:
        slot = round(position)

        if slot not in self.groups:
            return None

        group = self.groups[slot]
        return f"{self.slotNames[slot]}  {group.netProfit:+.2f}  ({group.trades} trades, {group.winRate():.1f}% winning)"


class StatsTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.closedPositions = []
        self.rendered = None
        self.defaultDay = date.today() - timedelta(days=CHART_DAYS)
        self.firstDayEdit = QDateEdit(self.defaultDay)
        self.firstDayEdit.setCalendarPopup(True)
        self.firstDayEdit.setDisplayFormat("dd/MM/yyyy")
        # A date being typed only counts once it is finished
        self.firstDayEdit.setKeyboardTracking(False)
        self.firstDayEdit.dateChanged.connect(self.renderPeriod)
        self.periodLabel = QLabel()
        periodLayout = QHBoxLayout()
        periodLayout.setSpacing(8)
        periodLayout.addWidget(QLabel("Positions closed since"))
        periodLayout.addWidget(self.firstDayEdit)
        periodLayout.addWidget(self.periodLabel)
        periodLayout.addStretch()
        self.figureLabels = []
        figuresLayout = QGridLayout()
        figuresLayout.setHorizontalSpacing(16)
        figuresLayout.setVerticalSpacing(10)

        for index in range(FIGURE_ROWS * FIGURE_COLUMNS):
            titleLabel, valueLabel = QLabel(), QLabel()
            tileLayout = QVBoxLayout()
            tileLayout.setSpacing(0)
            tileLayout.addWidget(titleLabel)
            tileLayout.addWidget(valueLabel)
            figuresLayout.addLayout(tileLayout, index // FIGURE_COLUMNS, index % FIGURE_COLUMNS)
            self.figureLabels.append((titleLabel, valueLabel))

        for column in range(FIGURE_COLUMNS):
            figuresLayout.setColumnStretch(column, 1)

        self.tradesPerPair = PairBars("Trades per pair (% winning)")
        self.pnlPerPair = PairBars("PnL per pair (USDT)")
        self.weekdayPlot = ResultPlot("PnL by weekday of opening (USDT)", WEEKDAYS)
        self.hourPlot = ResultPlot("PnL by hour of opening (USDT)", HOURS)
        timeLayout = QVBoxLayout()
        timeLayout.setSpacing(6)
        timeLayout.addWidget(self.weekdayPlot)
        timeLayout.addWidget(self.hourPlot)
        chartsLayout = QHBoxLayout()
        chartsLayout.setSpacing(10)
        chartsLayout.addWidget(self.tradesPerPair, 3)
        chartsLayout.addWidget(self.pnlPerPair, 4)
        chartsLayout.addLayout(timeLayout, 4)
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        layout.addLayout(periodLayout)
        layout.addLayout(figuresLayout)
        layout.addLayout(chartsLayout, 1)
        self.setLayout(layout)

    def refresh(self, closedPositions: list) -> None:
        self.closedPositions = closedPositions
        isDefault = self.firstDayEdit.date().toPyDate() == self.defaultDay
        self.defaultDay = date.today() - timedelta(days=CHART_DAYS)

        if isDefault:
            # Until another date is chosen, the period moves on with each new day
            self.firstDayEdit.setDate(self.defaultDay)

        self.renderPeriod()

    def renderPeriod(self) -> None:
        firstDay = self.firstDayEdit.date().toPyDate()

        if self.rendered is not None and self.rendered[0] is self.closedPositions and self.rendered[1] == firstDay:
            return

        self.rendered = (self.closedPositions, firstDay)
        firstMs = datetime.combine(firstDay, time.min).timestamp() * 1000
        stats = Stats([item for item in self.closedPositions if item.closeTime >= firstMs])
        self.renderFigures(stats)
        byTrades = sorted(stats.bySymbol.items(), key=lambda item: (-item[1].trades, item[0]))
        byProfit = sorted(stats.bySymbol.items(), key=lambda item: -item[1].netProfit)
        self.tradesPerPair.render([(symbol, group.trades, f"{group.trades} ({group.winRate():.0f}%)", LINE_COLOR) for symbol, group in byTrades])
        self.pnlPerPair.render([(symbol, group.netProfit, f"{group.netProfit:+.2f}", NEGATIVE_COLOR if group.netProfit < 0 else POSITIVE_COLOR) for symbol, group in byProfit])
        self.weekdayPlot.render(stats.byWeekday)
        self.hourPlot.render(stats.byHour)

    def renderFigures(self, stats: Stats) -> None:
        self.periodLabel.setText("Fees and funding included" if stats.trades else "No closed positions in this period")
        figures = buildFigures(stats) or [("", "", None)] * len(self.figureLabels)

        for (titleLabel, valueLabel), (title, text, amount) in zip(self.figureLabels, figures):
            color = TEXT_COLOR if amount is None else NEGATIVE_COLOR if amount < 0 else POSITIVE_COLOR
            titleLabel.setText(title)
            valueLabel.setText(text)
            valueLabel.setStyleSheet(f"color: {color}; font-size: 13pt; font-weight: bold;")
