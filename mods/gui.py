import threading
from datetime import date, datetime

from PyQt6.QtWidgets import QMainWindow, QTableWidget, QTableWidgetItem, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QPushButton, QTextEdit, QPlainTextEdit, QDialog, QLineEdit, QMessageBox, QHeaderView, QAbstractItemView, QSplitter, QTabWidget
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from mods import alarms
from mods import api
from mods import greentime
from mods import logger
from mods import websocket
from mods.charts import BalanceCharts
from mods.history import RECENT_LIMIT
from mods.timebar import SHARES_ROLE, TimeBarDelegate


class AlarmDialog(QDialog):
    def __init__(self, position, parent=None):
        super().__init__(parent)
        self.position = position
        self.lineEdits = []
        self.setWindowTitle(f"Price Alarms - {position.symbol} {position.side}")
        self.setFixedWidth(320)
        self.setStyleSheet("""
            QDialog { background-color: #252525; }
            QLabel { color: #e0e0e0; }
            QLineEdit { background-color: #1a1a1a; color: #e0e0e0; border: 1px solid #3a3a3a; padding: 4px; }
        """)
        self.mainLayout = QVBoxLayout()
        self.rowsLayout = QVBoxLayout()
        existingAlarms = alarms.getAlarms(position.positionId)
        if existingAlarms:
            for price in existingAlarms:
                self.addRow(str(price))
        else:
            self.addRow("")
        self.mainLayout.addLayout(self.rowsLayout)
        addButton = QPushButton("+")
        addButton.setFixedWidth(30)
        addButton.setStyleSheet("background-color: #3b82f6; color: white; font-weight: bold; border: none; padding: 4px;")
        addButton.clicked.connect(lambda: self.addRow(""))
        saveButton = QPushButton("save")
        saveButton.setStyleSheet("background-color: #a3e635; color: #1a1a1a; font-weight: bold; border: none; padding: 6px 16px;")
        saveButton.clicked.connect(self.onSave)
        bottomLayout = QHBoxLayout()
        bottomLayout.addWidget(addButton)
        bottomLayout.addStretch()
        bottomLayout.addWidget(saveButton)
        self.mainLayout.addLayout(bottomLayout)
        self.setLayout(self.mainLayout)

    def addRow(self, value: str) -> None:
        rowLayout = QHBoxLayout()
        lineEdit = QLineEdit(value)
        lineEdit.setPlaceholderText("Price")
        lineEdit.setFixedWidth(140)
        rowLayout.addWidget(lineEdit)
        rowLayout.addStretch()
        self.lineEdits.append(lineEdit)
        self.rowsLayout.addLayout(rowLayout)

    def onSave(self) -> None:
        prices = []
        for lineEdit in self.lineEdits:
            text = lineEdit.text().strip()
            if text:
                try:
                    prices.append(float(text))
                except ValueError:
                    continue
        alarms.setAlarms(self.position.positionId, prices)
        logger.info(f"Alarms saved for {self.position.symbol} {self.position.side}: {prices}")
        self.accept()


class PositionMonitorWindow(QMainWindow):
    WINDOW_WIDTH = 1400
    WINDOW_HEIGHT = 950
    RAW_MAX_LINES = 100
    HISTORY_ROW_HEIGHT = 22
    HISTORY_HEADERS = ["Closed", "Symbol", "Side", "Lev", "PnL", "ROI", "Duration", "Green / Red time"]
    TIME_BAR_COLUMN = 7
    logSignal = pyqtSignal(str)
    rawSignal = pyqtSignal(str)
    priceSignal = pyqtSignal(str)
    errorSignal = pyqtSignal(str)

    def __init__(self, account):
        super().__init__()
        self.account = account
        self.setWindowTitle("PosMon - Position Monitor")
        self.setGeometry(100, 50, self.WINDOW_WIDTH, self.WINDOW_HEIGHT)
        tabs = QTabWidget()
        self.setCentralWidget(tabs)
        monitorTab = QWidget()
        tabs.addTab(monitorTab, "Monitor")
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        self.statusLabel = QLabel("Updating...")
        statusFont = QFont()
        statusFont.setPointSize(9)
        self.statusLabel.setFont(statusFont)
        self.statusLabel.setStyleSheet("color: #888888;")
        self.balanceLabel = QLabel()
        balanceFont = QFont()
        balanceFont.setPointSize(18)
        balanceFont.setBold(True)
        self.balanceLabel.setFont(balanceFont)
        self.balanceLabel.setStyleSheet("color: #e0e0e0;")
        self.dailyPnlLabel = QLabel()
        self.dailyPnlLabel.setFont(statusFont)
        self.floatingPnlLabel = QLabel()
        self.floatingPnlLabel.setFont(statusFont)
        pnlLayout = QHBoxLayout()
        pnlLayout.setSpacing(16)
        pnlLayout.addStretch()
        pnlLayout.addWidget(self.floatingPnlLabel)
        pnlLayout.addWidget(self.dailyPnlLabel)
        balanceLayout = QVBoxLayout()
        balanceLayout.setSpacing(2)
        balanceLayout.addWidget(self.balanceLabel, alignment=Qt.AlignmentFlag.AlignRight)
        balanceLayout.addLayout(pnlLayout)
        statusLayout = QHBoxLayout()
        statusLayout.addWidget(self.statusLabel)
        statusLayout.addStretch()
        statusLayout.addLayout(balanceLayout)
        layout.addLayout(statusLayout)
        self.table = QTableWidget()
        self.table.setColumnCount(12)
        self.table.setHorizontalHeaderLabels([
            "Symbol",
            "Side",
            "Inv",
            "Qty",
            "Entry",
            "Bid",
            "Ask",
            "PnL fee incl.",
            "ROI",
            "TP",
            "SL",
            "Actions"
        ])

        self.table.horizontalHeader().setStretchLastSection(False)
        self.applyTheme()
        layout.addWidget(self.table, 6)
        self.renderedClosedPositions = None
        self.historyTable = self.createHistoryTable()
        self.historyTable.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        headerHeight = self.historyTable.horizontalHeader().sizeHint().height()
        self.historyTable.setFixedHeight(headerHeight + RECENT_LIMIT * self.HISTORY_ROW_HEIGHT + 4)
        self.fullHistoryTable = self.createHistoryTable()
        historyTab = QWidget()
        historyTabLayout = QVBoxLayout()
        historyTabLayout.setContentsMargins(12, 12, 12, 12)
        historyTabLayout.addWidget(self.fullHistoryTable)
        historyTab.setLayout(historyTabLayout)
        tabs.addTab(historyTab, "History")
        self.renderedBalance = None
        self.balanceCharts = BalanceCharts()
        self.balanceCharts.setFixedHeight(self.historyTable.height())
        historyLayout = QHBoxLayout()
        historyLayout.addWidget(self.historyTable, 6)
        historyLayout.addWidget(self.balanceCharts, 4)
        layout.addLayout(historyLayout)
        self.logText = QTextEdit()
        self.logText.setReadOnly(True)
        self.logText.setStyleSheet("background-color: #1a1a1a; color: #e0e0e0; font-family: Courier; font-size: 9pt; border: none;")
        # Websocket traffic is constant, so the raw panel keeps only the latest lines
        self.rawText = QPlainTextEdit()
        self.rawText.setReadOnly(True)
        self.rawText.setMaximumBlockCount(self.RAW_MAX_LINES)
        self.rawText.setStyleSheet("background-color: #1a1a1a; color: #e0e0e0; font-family: Courier; font-size: 9pt; border: none;")
        logsSplitter = QSplitter(Qt.Orientation.Horizontal)
        logsSplitter.setChildrenCollapsible(False)
        logsSplitter.setHandleWidth(6)
        logsSplitter.addWidget(self.logText)
        logsSplitter.addWidget(self.rawText)
        logsSplitter.setStretchFactor(0, 2)
        logsSplitter.setStretchFactor(1, 3)
        # Initial split 40% log / 60% websocket; Qt scales these proportionally to the real width
        logsSplitter.setSizes([400, 600])
        layout.addWidget(logsSplitter, 4)
        monitorTab.setLayout(layout)
        self.logSignal.connect(self.addLog)
        self.errorSignal.connect(self.onError)
        logger.setLogCallback(self.logSignal.emit)
        self.rawSignal.connect(self.addRaw)
        self.rowPositions = []
        self.priceSignal.connect(self.updatePrices)
        websocket.setRawCallback(self.rawSignal.emit)
        self.timer = QTimer()
        self.timer.timeout.connect(self.updateTable)
        self.timer.start(1000)

    def applyTheme(self) -> None:
        darkStylesheet = """
            QMainWindow {
                background-color: #1e1e1e;
            }

            QTableWidget {
                background-color: #252525;
                alternate-background-color: #2a2a2a;
                gridline-color: #3a3a3a;
                border: none;
            }

            QTableWidget::item {
                padding: 6px;
                border: none;
            }

            QHeaderView::section {
                background-color: #404040;
                color: #ffffff;
                padding: 8px;
                border: none;
                font-weight: bold;
                font-size: 11pt;
            }

            QTableWidget::item:selected {
                background-color: #404040;
            }

            QLabel {
                color: #888888;
            }

            QTabWidget::pane {
                border: none;
            }

            QTabBar::tab {
                background-color: #252525;
                color: #888888;
                padding: 6px 16px;
            }

            QTabBar::tab:selected {
                background-color: #404040;
                color: #ffffff;
            }
        """

        self.setStyleSheet(darkStylesheet)
        self.table.setAlternatingRowColors(True)
        headerFont = self.table.horizontalHeader().font()
        headerFont.setPointSize(10)
        headerFont.setBold(True)
        self.table.horizontalHeader().setFont(headerFont)
        self.table.setRowHeight(0, 32)
        cellFont = QFont()
        cellFont.setPointSize(10)
        self.table.setFont(cellFont)

    def createHistoryTable(self) -> QTableWidget:
        historyTable = QTableWidget()
        historyTable.setColumnCount(len(self.HISTORY_HEADERS))
        historyTable.setHorizontalHeaderLabels(self.HISTORY_HEADERS)
        historyTable.setStyleSheet("QTableWidget::item { padding: 0px 4px; } QHeaderView::section { padding: 2px; }")
        historyTable.setAlternatingRowColors(True)
        historyTable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        historyTable.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        historyTable.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        historyTable.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        historyTable.horizontalHeader().setSectionResizeMode(self.TIME_BAR_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        historyTable.setItemDelegateForColumn(self.TIME_BAR_COLUMN, TimeBarDelegate(historyTable))
        historyTable.verticalHeader().setVisible(False)
        historyTable.verticalHeader().setMinimumSectionSize(self.HISTORY_ROW_HEIGHT)
        historyTable.verticalHeader().setDefaultSectionSize(self.HISTORY_ROW_HEIGHT)
        cellFont = QFont()
        cellFont.setPointSize(10)
        historyTable.setFont(cellFont)
        return historyTable

    def createItem(self, value: str, isColorized: bool) -> QTableWidgetItem:
        item = QTableWidgetItem(value)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        cellFont = QFont()
        cellFont.setPointSize(10)
        item.setFont(cellFont)

        if isColorized:
            isNegative = float(value.rstrip('%')) < 0

            if isNegative:
                item.setForeground(QColor("#ff6b6b"))
            else:
                item.setForeground(QColor("#51cf66"))
        else:
            item.setForeground(QColor("#e0e0e0"))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return item

    def updateHistoryTables(self) -> None:
        closedPositions = self.account.closedPositions

        if closedPositions is self.renderedClosedPositions:
            return

        self.renderedClosedPositions = closedPositions
        self.fillHistoryTable(self.historyTable, closedPositions[:RECENT_LIMIT])
        self.fillHistoryTable(self.fullHistoryTable, closedPositions)

    def fillHistoryTable(self, historyTable: QTableWidget, closedPositions: list) -> None:
        historyTable.setRowCount(len(closedPositions))

        for row, closedPosition in enumerate(closedPositions):
            items = [
                (datetime.fromtimestamp(closedPosition.closeTime / 1000).strftime("%d/%m/%Y %H:%M"), False),
                (closedPosition.symbol.replace("-USDT", ""), False),
                (closedPosition.side, False),
                (f"{closedPosition.leverage}X", False),
                (f"{closedPosition.netProfit:.2f}", True),
                (f"{closedPosition.calculateRoi():.2f}%", True),
                (self.formatDuration(closedPosition.closeTime - closedPosition.openTime), False)
            ]

            for col, (value, isColorized) in enumerate(items):
                historyTable.setItem(row, col, self.createItem(value, isColorized))

            historyTable.setItem(row, self.TIME_BAR_COLUMN, self.createTimeBarItem(closedPosition))

    def updateBalanceCharts(self) -> None:
        # The date is part of the state so the day that just finished appears at 00:00
        history, today = self.account.balanceHistory, date.today()

        if self.renderedBalance is not None and self.renderedBalance[0] is history and self.renderedBalance[1] == today:
            return

        self.renderedBalance = (history, today)
        self.balanceCharts.render(history)
        balance = history.currentBalance()
        self.balanceLabel.setText("Balance: -" if balance is None else f"Balance: {balance:.2f} USDT")

    def updateDailyPnl(self) -> None:
        midnightMs = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
        dailyPnl = sum(closedPosition.netProfit for closedPosition in self.account.closedPositions if closedPosition.closeTime >= midnightMs)
        self.showPnl(self.dailyPnlLabel, "Today PnL", dailyPnl)

    def updateFloatingPnl(self) -> None:
        floatingPnl = sum(position.calculatePnl() for position in list(self.account.positions.values()))
        self.showPnl(self.floatingPnlLabel, "Flotante", floatingPnl)

    def showPnl(self, label: QLabel, title: str, pnl: float) -> None:
        color = "#ff6b6b" if pnl < 0 else "#51cf66"
        label.setText(f"{title}: {pnl:+.2f} USDT")
        label.setStyleSheet(f"color: {color}; font-weight: bold;")

    def createTimeBarItem(self, closedPosition) -> QTableWidgetItem:
        times = greentime.find(self.account, closedPosition)

        if times is None:
            return self.createItem("-", False)

        # Shares over the whole life of the position: the part of the bar left unpainted is the time the app was closed
        greenMs, redMs = times["greenMs"], times["redMs"]
        totalMs = max(closedPosition.closeTime - closedPosition.openTime, greenMs + redMs, 1)
        item = self.createItem("", False)
        item.setData(SHARES_ROLE, (greenMs / totalMs, redMs / totalMs))
        return item

    def formatDuration(self, durationMs: int) -> str:
        totalMinutes = max(durationMs, 0) // 60000
        days, remainingMinutes = divmod(totalMinutes, 1440)
        hours, minutes = divmod(remainingMinutes, 60)

        if days:
            return f"{days}d {hours}h {minutes}m"

        if hours:
            return f"{hours}h {minutes}m"

        return f"{minutes}m"

    def updateTable(self) -> None:
        positions = sorted(
            self.account.positions.values(),
            key=lambda position: (position.symbol, position.side)
        )

        self.rowPositions = positions

        self.table.setRowCount(len(positions))

        for row, position in enumerate(positions):
            pnl = position.calculatePnl()
            roi = position.calculateRoi()
            tpDisplay = self.formatOrders(position.takeProfitOrders, position)
            slDisplay = self.formatOrders(position.stopLossOrders, position)
            symbolDisplay = position.symbol.replace("-USDT", "")
            sideDisplay = f"{position.side} {int(position.leverage)}X"
            investment = position.entryPrice * position.quantity / position.leverage
            investment = round(investment, 2)
            items = [
                (symbolDisplay, False),
                (sideDisplay, False),
                (f"{investment:.2f}", False),
                (f"{position.quantity:.4f}", False),
                (f"{position.entryPrice:.4f}", False),
                (f"{position.bid:.4f}", False),
                (f"{position.ask:.4f}", False),
                (f"{pnl:.2f}", True),
                (f"{roi:.2f}%", True),
                (tpDisplay, False),
                (slDisplay, False)
            ]

            for col, (value, isColorized) in enumerate(items):
                self.table.setItem(row, col, self.createItem(value, isColorized))

            actionsWidget = QWidget()
            actionsLayout = QHBoxLayout()
            actionsLayout.setContentsMargins(2, 2, 2, 2)
            actionsLayout.setSpacing(4)
            closeButton = QPushButton("X")
            closeButton.setStyleSheet("background-color: #ff6b6b; color: white; font-weight: bold; border: none; padding: 4px;")
            closeButton.clicked.connect(lambda checked, r=row: self.onClosePosition(r))
            alarmButton = QPushButton("\U0001F514")
            alarmButton.setStyleSheet("background-color: #404040; color: white; border: none; padding: 4px;")
            alarmButton.clicked.connect(lambda checked, r=row: self.onOpenAlarms(r))
            actionsLayout.addWidget(closeButton)
            actionsLayout.addWidget(alarmButton)
            actionsWidget.setLayout(actionsLayout)
            self.table.setCellWidget(row, 11, actionsWidget)

        tableViewportWidth = self.table.viewport().width()
        actionsColWidth = 120
        availableForData = tableViewportWidth - actionsColWidth
        baseColWidth = availableForData // 11
        symbolWidth = int(baseColWidth * 0.75)
        spaceGained = baseColWidth - symbolWidth
        tpslBonus = spaceGained // 2
        self.table.setColumnWidth(0, symbolWidth)
        for col in range(1, 9):
            self.table.setColumnWidth(col, baseColWidth)
        self.table.setColumnWidth(9, baseColWidth + tpslBonus)
        self.table.setColumnWidth(10, baseColWidth + tpslBonus)
        remainingWidth = tableViewportWidth - sum([symbolWidth] + [baseColWidth] * 8 + [baseColWidth + tpslBonus, baseColWidth + tpslBonus])
        self.table.setColumnWidth(11, max(remainingWidth, 100))
        self.table.setRowHeight(0, 28)

        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, 32)

        self.updateHistoryTables()
        self.updateDailyPnl()
        self.updateFloatingPnl()
        self.updateBalanceCharts()
        self.statusLabel.setText("Last update: just now")


    def formatOrders(self, orders: list, position) -> str:
        if not orders:
            return "-"
        formatted = []
        for order in orders:
            price = order.triggerPrice
            # Quantity 0 means the order closes the whole position
            quantity = order.quantity if 0 < order.quantity < position.quantity else position.quantity
            pnl = position.pnlAt(price) * quantity / position.quantity if position.quantity else 0.0
            formatted.append(f"{price:.4f} ({pnl:+.2f})")
        return " | ".join(formatted)

    def updatePrices(self, symbol: str) -> None:
        # Called on every ticker: refresh only Bid, Ask, PnL and ROI of that symbol's rows
        for row, rowPosition in enumerate(self.rowPositions):
            if rowPosition.symbol != symbol or row >= self.table.rowCount():
                continue

            position = self.account.positions.get(rowPosition.positionKey())

            if position is None:
                continue

            items = [
                (5, f"{position.bid:.4f}", False),
                (6, f"{position.ask:.4f}", False),
                (7, f"{position.calculatePnl():.2f}", True),
                (8, f"{position.calculateRoi():.2f}%", True)
            ]

            for col, value, isColorized in items:
                self.table.setItem(row, col, self.createItem(value, isColorized))

        self.updateFloatingPnl()

    def onClosePosition(self, row: int) -> None:
        position = self.rowPositions[row]
        logger.info(f"Close position: {position.symbol} {position.side}")
        # REST call off the GUI thread; the private websocket refreshes the table once it closes
        threading.Thread(target=self.closePosition, args=(position,), daemon=True).start()

    def closePosition(self, position) -> None:
        try:
            api.closePosition(position.positionId)
            logger.info(f"Position closed: {position.symbol} {position.side}")
        except Exception as exception:
            logger.error(f"Unable to close {position.symbol} {position.side}: {exception}")

    def onOpenAlarms(self, row: int) -> None:
        position = self.rowPositions[row]
        dialog = AlarmDialog(position, self)
        dialog.exec()

    def showError(self, message: str) -> None:
        self.errorSignal.emit(message)

    def onError(self, message: str) -> None:
        QMessageBox.critical(self, "PosMon - Error", message)

    def addLog(self, message: str) -> None:
        self.logText.append(message)
        scrollBar = self.logText.verticalScrollBar()
        scrollBar.setValue(scrollBar.maximum())

    def addRaw(self, message: str) -> None:
        self.rawText.appendPlainText(message)
        scrollBar = self.rawText.verticalScrollBar()
        scrollBar.setValue(scrollBar.maximum())

    def closeEvent(self, event) -> None:
        self.timer.stop()
        event.accept()
