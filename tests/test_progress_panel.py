"""Проверки панели прогресса без загрузки аудио."""

import os
import unittest
from collections import deque
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QDialogButtonBox
    from app.localization import install_russian
    from app.progress_panel import ProgressPanel
except ModuleNotFoundError:
    QApplication = None


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class ProgressPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_parallel_tracks_progress_and_aggregate_speed(self):
        panel = ProgressPanel(None)
        panel.reset(2)
        panel.update_track({'id': 'a', 'collection': 'A', 'title': 'Трек 1', 'phase': 'preparing'})
        panel.update_track({'id': 'b', 'collection': 'A', 'title': 'Трек 2', 'phase': 'preparing'})
        panel.update_track({'id': 'a', 'phase': 'downloading', 'bytes': 1024 * 1024, 'total': 2 * 1024 * 1024})
        panel.update_track({'id': 'b', 'phase': 'downloading', 'bytes': 1024 * 1024, 'total': None})
        self.assertEqual(panel.table.rowCount(), 2)
        self.assertEqual(panel.table.cellWidget(panel.rows['a'], 1).value(), 500)
        self.assertEqual(panel.table.cellWidget(panel.rows['b'], 1).maximum(), 0)
        panel.samples = deque([(8.0, 0)])
        with patch('app.progress_panel.time.monotonic', return_value=10.0):
            panel.update_speed()
        self.assertIn('1.0 МБ/с', panel.speed.text())
        panel.update_track({'id': 'a', 'phase': 'done'})
        self.assertNotIn('a', panel.rows)
        self.assertEqual(panel.table.rowCount(), 1)
        panel.update_track({'id': 'a', 'phase': 'downloading', 'bytes': 1024 * 1024, 'total': 2 * 1024 * 1024})
        self.assertEqual(panel.table.rowCount(), 1)
        panel.update_track({'id': 'b', 'phase': 'error', 'summary': 'Ошибка сети', 'advice': 'Повторите позже'})
        self.assertIn('Повторите позже', panel.table.item(panel.rows['b'], 2).toolTip())
        panel.finish()
        self.assertFalse(panel.cancel_button.isEnabled())
        self.assertEqual(panel.speed.text(), 'Скорость: 0 КБ/с')
        panel.close()

    def test_standard_buttons_are_russian(self):
        translator = install_russian(self.app)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No |
                               QDialogButtonBox.StandardButton.Cancel)
        self.assertIn('Да', box.button(QDialogButtonBox.StandardButton.Yes).text())
        self.assertIn('Нет', box.button(QDialogButtonBox.StandardButton.No).text())
        self.assertEqual(box.button(QDialogButtonBox.StandardButton.Cancel).text(), 'Отмена')
        self.app.removeTranslator(translator)

    def test_panel_can_be_hidden_reopened_and_cancel_clicked(self):
        panel = ProgressPanel(None)
        panel.reset(1)
        seen = []
        panel.cancel_requested.connect(lambda: seen.append('cancel'))
        panel.update_track({'id': 'a', 'collection': 'Альбом', 'title': 'Трек', 'phase': 'preparing'})
        panel.show()
        self.app.processEvents()
        panel.hide()
        self.assertEqual(panel.table.rowCount(), 1)
        panel.show()
        self.app.processEvents()
        panel.cancel_button.click()
        self.assertEqual(seen, ['cancel'])
        panel.close()
