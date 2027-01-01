"""Отрисовка значка уведомлений в цветах приложения."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def notification_icon(color):
    source = (Path(__file__).parent / 'assets' / 'notification.svg').read_bytes()
    source = source.replace(b'currentColor', color.encode('ascii'))
    renderer = QSvgRenderer(QByteArray(source))
    if not renderer.isValid():
        raise ValueError('Не удалось открыть значок уведомлений.')
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, 48, 48))
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)
