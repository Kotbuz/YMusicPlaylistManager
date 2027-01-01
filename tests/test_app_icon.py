"""Проверка иконки приложения и размеров для Windows."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    import app.main as application
except ModuleNotFoundError:
    QApplication = None


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class AppIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_icon_has_windows_sizes_and_is_applied_to_window(self):
        path = Path(application.__file__).parent / 'assets' / 'app.ico'
        icon = QIcon(str(path))
        self.assertFalse(icon.isNull())
        sizes = {(size.width(), size.height()) for size in icon.availableSizes()}
        self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)}.issubset(sizes))
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(application, 'load_settings', return_value={}), \
             patch.object(application, 'load_token', return_value=None), \
             patch.object(application, 'WorkStore', return_value=application.WorkStore(Path(temporary) / 'state.json')):
            window = application.Window()
            self.assertFalse(window.windowIcon().isNull())
            window.close()
