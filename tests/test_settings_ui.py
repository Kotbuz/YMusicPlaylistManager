"""Проверки окна настроек без сетевых запросов."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QPushButton, QSpinBox
    import app.main as application
except ModuleNotFoundError:
    QApplication = None


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class SettingsWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_account_path_and_parallelism_are_in_settings(self):
        with patch.object(application, 'load_settings', return_value={}), \
             patch.object(application, 'load_token', return_value=None), \
             patch.object(application, 'load_parallelism', return_value=3), \
             patch.object(application, 'save_parallelism') as save:
            window = application.Window()
            window.show()
            self.app.processEvents()
            self.assertFalse(window.token.isVisible())
            self.assertFalse(window.path.isVisible())
            self.assertEqual(window.parallelism.value(), 3)
            self.assertEqual(window.parallelism.buttonSymbols(), QSpinBox.ButtonSymbols.NoButtons)
            window.show_settings()
            self.app.processEvents()
            self.assertFalse(window.settings_page.isWindow())
            manual = next(b for b in window.settings_page.findChildren(QPushButton) if b.text() == 'Ввести токен вручную')
            manual.click()
            self.assertTrue(window.token.isVisible())
            self.assertTrue(window.path.isVisible())
            plus = next(button for button in window.settings_page.findChildren(QPushButton) if button.text() == '+')
            plus.click()
            save.assert_called_once_with(4)
            window.path.setText('M:/Music')
            self.assertIn('M:/Music', window.destination_summary.text())
            window.nav_buttons[0].click()
            window.close()

    def test_search_selection_and_progress_survive_navigation(self):
        with patch.object(application, 'load_settings', return_value={}), \
             patch.object(application, 'load_token', return_value=None):
            window = application.Window()
        self.addCleanup(window.close)
        window.show()
        for title in ('Первый', 'ВТОРОЙ'):
            window.list.addTopLevelItem(application.QTreeWidgetItem([title]))
        window.search.setText('втор')
        item = window.list.topLevelItem(1)
        item.setSelected(True)
        window.progress_bar.show()
        window.update_progress(3, 10, 'Трек')
        window.settings_button.click()
        self.assertTrue(window.progress_bar.isVisible())
        self.assertEqual(window.progress_bar.text(), '30%')
        self.assertFalse(window.progress_panel.isVisible())
        window.nav_buttons[0].click()
        self.assertEqual(window.search.text(), 'втор')
        self.assertTrue(window.list.topLevelItem(0).isHidden())
        self.assertEqual(window.list.selectedItems(), [item])

    def test_button_groups_have_consistent_sizes_and_visible_steps(self):
        from app.theme import STYLESHEET
        previous = self.app.styleSheet()
        self.app.setStyleSheet(STYLESHEET)
        try:
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'load_parallelism', return_value=3):
                window = application.Window()
            window.show()
            window.show_settings()
            self.app.processEvents()
            self.assertEqual(window.auth_button.height(), window.settings_connect_button.height())
            self.assertLessEqual(abs(window.auth_button.width() - window.settings_connect_button.width()), 1)
            self.assertEqual(window.save_button.height(), window.shuffle_button.height())
            buttons = [button for button in window.settings_page.findChildren(QPushButton)
                       if button.objectName() == 'stepButton']
            self.assertEqual({button.text() for button in buttons}, {'−', '+'})
            self.assertTrue(all(button.width() == 40 and button.height() == 40 for button in buttons))
            window.nav_buttons[0].click()
            window.close()
        finally:
            self.app.setStyleSheet(previous)
