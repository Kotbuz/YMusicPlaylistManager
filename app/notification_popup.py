"""Всплывающая панель уведомлений, привязанная к кнопке."""

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QDialog, QWidget


class NotificationPopup(QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName('notificationPopup')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle('Уведомления')
        self.resize(520, 390)
        self.arrow_x = 480
        self.anchor_button = None

    def show_below(self, button):
        self.anchor_button = button
        anchor = button.mapToGlobal(QPoint(button.width() // 2, button.height()))
        screen = QGuiApplication.screenAt(anchor) or button.screen()
        area = screen.availableGeometry()
        width = min(520, area.width())
        height = min(390, max(100, area.bottom() - anchor.y() + 1))
        self.resize(width, height)
        left = max(area.left(), min(anchor.x() - width + 35, area.right() - width + 1))
        self.arrow_x = max(18, min(width - 18, anchor.x() - left))
        self.move(left, anchor.y())
        self.show()
        # Не обрабатываем события всего приложения во время создания окна Qt.
        if self.isVisible():
            QApplication.instance().installEventFilter(self)
        self.raise_()
        self.activateWindow()

    def eventFilter(self, watched, event):
        try:
            if (event.type() == QEvent.Type.MouseButtonPress and self.isVisible()
                    and isinstance(watched, QWidget) and watched is not self.anchor_button
                    and watched is not self and not self.isAncestorOf(watched)):
                self.hide()
        except RuntimeError:
            return False
        return False

    def hideEvent(self, event):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            body = QPainterPath()
            body.addRoundedRect(QRectF(0.5, 10.5, self.width() - 1, self.height() - 11), 10, 10)
            arrow = QPainterPath()
            arrow.addPolygon(QPolygonF([QPointF(self.arrow_x - 10, 11),
                                        QPointF(self.arrow_x, 1),
                                        QPointF(self.arrow_x + 10, 11)]))
            arrow.closeSubpath()
            painter.setPen(QPen(QColor('#46513e'), 1))
            painter.setBrush(QColor('#191d19'))
            painter.drawPath(body.united(arrow))
        finally:
            painter.end()
