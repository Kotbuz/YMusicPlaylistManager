"""Проверка поведения панели уведомлений без сетевого доступа."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import app.main as application
except ModuleNotFoundError:
    QApplication = None


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class NotificationPopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        store = application.WorkStore(Path(self.temporary.name) / 'state.json')
        with patch.object(application, 'load_settings', return_value={}), \
             patch.object(application, 'load_token', return_value=None), \
             patch.object(application, 'WorkStore', return_value=store):
            self.window = application.Window()
        self.window.resize(820, 600)
        self.window.move(-80, 20)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.notifications.hide()
        self.window.close()
        self.app.processEvents()

    def test_popup_anchor_history_and_escape(self):
        self.window.add_event('Тестовое уведомление')
        QTest.mouseClick(self.window.notify_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        popup = self.window.notifications
        self.assertTrue(popup.isVisible())
        anchor = self.window.notify_button.mapToGlobal(QPoint(self.window.notify_button.width() // 2, self.window.notify_button.height()))
        self.assertEqual(popup.x() + popup.arrow_x, anchor.x())
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(popup.isVisible())
        self.assertIn('Тестовое уведомление', self.window.events.topLevelItem(0).text(0))

    def test_close_by_button_and_click_outside(self):
        QTest.mouseClick(self.window.notify_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        QTest.mouseClick(self.window.notify_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertFalse(self.window.notifications.isVisible())
        QTest.mouseClick(self.window.notify_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        QTest.mouseClick(self.window.settings_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertFalse(self.window.notifications.isVisible())

    def test_popup_can_be_reopened_repeatedly(self):
        for _ in range(20):
            QTest.mouseClick(self.window.notify_button, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertTrue(self.window.notifications.isVisible())
            QTest.keyClick(self.window.notifications, Qt.Key.Key_Escape)
            self.app.processEvents()
            self.assertFalse(self.window.notifications.isVisible())

    def test_icon_color_tracks_unread_messages_without_text(self):
        button = self.window.notify_button
        self.assertEqual(button.text(), '')
        self.assertEqual(button.accessibleName(), 'Уведомления')
        self.assertEqual(button.icon().cacheKey(), self.window.notify_icon_idle.cacheKey())
        self.window.add_event('Новое уведомление')
        self.assertEqual(button.icon().cacheKey(), self.window.notify_icon_unread.cacheKey())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(button.icon().cacheKey(), self.window.notify_icon_idle.cacheKey())
        self.window.add_event('Сообщение во время просмотра')
        self.assertEqual(button.icon().cacheKey(), self.window.notify_icon_idle.cacheKey())
        self.window.notifications.hide()
        self.window.add_event('Ещё одно сообщение')
        self.assertEqual(button.icon().cacheKey(), self.window.notify_icon_unread.cacheKey())
