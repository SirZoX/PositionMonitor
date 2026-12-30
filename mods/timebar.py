from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QStyledItemDelegate

from mods.charts import NEGATIVE_COLOR, POSITIVE_COLOR


SHARES_ROLE = Qt.ItemDataRole.UserRole
MARGIN = 5


class TimeBarDelegate(QStyledItemDelegate):
    """Draws the (green, red) shares stored in the cell as a horizontal bar whose full width is 100%."""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        shares = index.data(SHARES_ROLE)

        if shares is None:
            return

        greenShare, redShare = shares
        area = QRectF(option.rect).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        greenWidth = area.width() * greenShare
        painter.fillRect(QRectF(area.left(), area.top(), greenWidth, area.height()), QColor(POSITIVE_COLOR))
        painter.fillRect(QRectF(area.left() + greenWidth, area.top(), area.width() * redShare, area.height()), QColor(NEGATIVE_COLOR))
