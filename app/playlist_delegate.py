"""Отрисовка отличий сохранённых плейлистов в списке."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QStyledItemDelegate

SAVED_ROLE = Qt.ItemDataRole.UserRole + 1


class PlaylistDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if not index.data(SAVED_ROLE):
            return
        painter.save()
        # Накладываем оттенок после стандартной отрисовки: таблица стилей Qt
        # может перекрывать цвет фона, заданный через QListWidgetItem.
        painter.fillRect(option.rect.adjusted(0, 1, 0, -1), QColor(155, 210, 63, 48))
        painter.fillRect(option.rect.left(), option.rect.top() + 4, 4,
                         max(0, option.rect.height() - 8), QColor('#bff03d'))
        painter.restore()
