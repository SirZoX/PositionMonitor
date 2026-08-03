from PyQt6.QtWidgets import QMainWindow, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QLabel, QPushButton, QTextEdit
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont
from mods import logger


class PositionMonitorWindow(QMainWindow):
    WINDOW_WIDTH = 1400
    def __init__(self, account):
        super().__init__()
        self.account = account
        self.setWindowTitle("PosMon - Position Monitor")
        self.setGeometry(100, 100, self.WINDOW_WIDTH, 700)
        centralWidget = QWidget()
        self.setCentralWidget(centralWidget)
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        self.statusLabel = QLabel("Updating...")
        statusFont = QFont()
        statusFont.setPointSize(9)
        self.statusLabel.setFont(statusFont)
        self.statusLabel.setStyleSheet("color: #888888;")
        layout.addWidget(self.statusLabel)
        self.table = QTableWidget()
        self.table.setColumnCount(12)
        self.table.setHorizontalHeaderLabels([
            "Symbol",
            "Side",
            "Qty",
            "Entry",
            "Bid",
            "Ask",
            "PnL",
            "ROI",
            "Lev",
            "TP",
            "SL",
            "Actions"
        ])

        self.table.horizontalHeader().setStretchLastSection(False)
        self.applyTheme()
        layout.addWidget(self.table, 6)
        self.logText = QTextEdit()
        self.logText.setReadOnly(True)
        self.logText.setStyleSheet("background-color: #1a1a1a; color: #e0e0e0; font-family: Courier; font-size: 9pt; border: none;")
        layout.addWidget(self.logText, 4)
        centralWidget.setLayout(layout)
        logger.setLogCallback(self.addLog)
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

    def updateTable(self) -> None:
        positions = sorted(
            self.account.positions.values(),
            key=lambda position: (position.symbol, position.side)
        )

        self.table.setRowCount(len(positions))

        for row, position in enumerate(positions):
            pnl = position.calculatePnl()
            roi = position.calculateRoi()
            tpDisplay = self.formatOrders(position.takeProfitOrders, position.entryPrice, position.side, position.leverage)
            slDisplay = self.formatOrders(position.stopLossOrders, position.entryPrice, position.side, position.leverage)
            symbolDisplay = position.symbol.replace("-USDT", "")
            items = [
                (symbolDisplay, False),
                (position.side, False),
                (f"{position.quantity:.4f}", False),
                (f"{position.entryPrice:.4f}", False),
                (f"{position.bid:.4f}", False),
                (f"{position.ask:.4f}", False),
                (f"{pnl:.2f}", True),
                (f"{roi:.2f}%", True),
                (str(position.leverage), False),
                (tpDisplay, False),
                (slDisplay, False)
            ]

            for col, (value, isColorized) in enumerate(items):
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

                self.table.setItem(row, col, item)

            closeButton = QPushButton("close")
            closeButton.setStyleSheet("background-color: #ff6b6b; color: white; font-weight: bold; border: none; padding: 4px;")
            closeButton.clicked.connect(lambda checked, r=row: self.onClosePosition(r))
            self.table.setCellWidget(row, 11, closeButton)

        tableViewportWidth = self.table.viewport().width()
        actionsColWidth = 100
        availableForData = tableViewportWidth - actionsColWidth
        baseColWidth = availableForData // 11
        symbolWidth = int(baseColWidth * 0.75)
        sideWidth = int(baseColWidth * 0.75)
        levWidth = int(baseColWidth * 0.5)
        spaceGained = (baseColWidth - symbolWidth) + (baseColWidth - sideWidth) + (baseColWidth - levWidth)
        tpslBonus = spaceGained // 2
        self.table.setColumnWidth(0, symbolWidth)
        self.table.setColumnWidth(1, sideWidth)
        for col in range(2, 8):
            self.table.setColumnWidth(col, baseColWidth)
        self.table.setColumnWidth(8, levWidth)
        self.table.setColumnWidth(9, baseColWidth + tpslBonus)
        self.table.setColumnWidth(10, baseColWidth + tpslBonus)
        remainingWidth = tableViewportWidth - sum([symbolWidth, sideWidth] + [baseColWidth] * 6 + [levWidth, baseColWidth + tpslBonus, baseColWidth + tpslBonus])
        self.table.setColumnWidth(11, max(remainingWidth, 100))
        self.table.setRowHeight(0, 28)

        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, 32)

        self.statusLabel.setText("Last update: just now")


    def formatOrders(self, orders: list, entryPrice: float, side: str, leverage: int) -> str:
        if not orders:
            return "-"
        formatted = []
        for order in orders:
            price = order.triggerPrice
            if entryPrice > 0:
                priceDiff = (price - entryPrice) / entryPrice * 100 * leverage
                direction = "+" if priceDiff > 0 else ""
                formatted.append(f"{price:.4f} ({direction}{priceDiff:.2f}%)")
            else:
                formatted.append(f"{price:.4f}")
        return " | ".join(formatted)

    def onClosePosition(self, row: int) -> None:
        position = list(self.account.positions.values())[row]
        logger.info(f"Close position: {position.symbol} {position.side}")

    def addLog(self, message: str) -> None:
        self.logText.append(message)
        scrollBar = self.logText.verticalScrollBar()
        scrollBar.setValue(scrollBar.maximum())

    def closeEvent(self, event) -> None:
        self.timer.stop()
        event.accept()
