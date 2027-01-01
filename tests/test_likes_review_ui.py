"""Проверка отдельного выбора файлов для удаления из понравившегося."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QListWidget
    import app.main as application
except ModuleNotFoundError:
    QApplication = None

from app.collections import Collection
from app.integrity import digest
from app.naming import write_json
from app.sync import build_plan, location
from app.volume import volume_identity
from app.work_state import WorkStore


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class LikesReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_only_explicitly_checked_candidate_is_selected(self):
        for checked in (False, True):
            with self.subTest(checked=checked), tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
                client = SimpleNamespace(me=SimpleNamespace(account=SimpleNamespace(uid=42)),
                                         users_likes_tracks=lambda: SimpleNamespace(tracks=[]))
                collection = Collection('likes', 'Мне нравится', 'likes')
                _, folder = location(client, collection, root)
                folder.mkdir()
                file = folder / 'old.mp3'
                file.write_bytes(b'old')
                write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': file.name},
                           'fingerprints': {'1:1': digest(file)}})
                plan = build_plan(client, collection, root)
                store = WorkStore(Path(root) / 'state.json')
                with patch.object(application, 'load_settings', return_value={}), \
                     patch.object(application, 'load_token', return_value=None), \
                     patch.object(application, 'WorkStore', return_value=store):
                    window = application.Window()
                window.client = client

                def accept(dialog):
                    if dialog.windowTitle() == 'Отдельная проверка удалений':
                        choices = dialog.findChild(QListWidget)
                        self.assertEqual(choices.item(0).checkState(), Qt.CheckState.Unchecked)
                        if checked:
                            choices.item(0).setCheckState(Qt.CheckState.Checked)
                    return QDialog.DialogCode.Accepted

                with patch.object(application.QDialog, 'exec', new=accept), \
                     patch.object(window, 'start'):
                    window.confirm_plans([plan], root, volume_identity(root))
                self.assertEqual(len(plan['deletes']), int(checked))
                self.assertTrue(file.exists())
                window.close()
