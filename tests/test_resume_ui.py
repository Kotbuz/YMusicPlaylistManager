"""Проверки восстановления задания в интерфейсе без сети."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    import app.main as application
except ModuleNotFoundError:
    QApplication = None

from app.collections import Collection
from app.volume import volume_identity
from app.work_state import WorkStore, describe_collection
from app.sync import build_plan
from app.naming import write_json
from app.integrity import digest


@unittest.skipIf(QApplication is None, 'Не установлен PySide6')
class ResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_resume_reuses_matching_account_and_rebuilds_plan(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            store = WorkStore(Path(root) / 'state.json')
            client = SimpleNamespace(me=SimpleNamespace(account=SimpleNamespace(uid=42)))
            collection = Collection('album', 'Test', '123')
            descriptor = describe_collection(client, collection)
            store.set_active(root, [descriptor], volume_identity(root))
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            window.client = client
            window.playlists = [collection]
            with patch.object(window, 'prepare_plans') as prepare:
                window.resume_job()
                prepare.assert_called_once_with([collection], root)
            self.assertIsNotNone(WorkStore(Path(root) / 'state.json').snapshot()['active'])
            window.close()

    def test_completed_login_schedules_single_resume_offer(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            store = WorkStore(Path(root) / 'state.json')
            client = SimpleNamespace(me=SimpleNamespace(account=SimpleNamespace(uid=42)))
            collection = Collection('album', 'Test', '123')
            store.set_active(root, [describe_collection(client, collection)], volume_identity(root))
            sections = [{'title': 'Альбомы', 'entries': [{'text': 'Test', 'playlist': collection}], 'note': ''}]
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            with patch.object(window, 'offer_resume') as offer:
                window.loaded((client, [], sections))
                self.app.processEvents()
                offer.assert_called_once()
                window.loaded((client, [], sections))
                self.app.processEvents()
                offer.assert_called_once()
            window.close()

    def test_resume_blocks_different_volume_and_keeps_job(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            store = WorkStore(Path(root) / 'state.json')
            client = SimpleNamespace(me=SimpleNamespace(account=SimpleNamespace(uid=42)))
            collection = Collection('album', 'Test', '123')
            store.set_active(root, [describe_collection(client, collection)], {'serial': 'different'})
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            window.client = client
            window.playlists = [collection]
            with patch.object(window, 'prepare_plans') as prepare, \
                 patch.object(application.QMessageBox, 'warning') as warning:
                window.resume_job()
                prepare.assert_not_called()
                warning.assert_called_once()
            self.assertIsNotNone(store.snapshot()['active'])
            window.close()

    def test_errors_are_available_after_restart_and_retry_clears_them(self):
        class Track:
            id = 1
            title = 'Test'
            artists = [SimpleNamespace(name='Artist')]
            albums = []
            fail = True

            def get_download_info(self):
                track = self
                class Info:
                    codec = 'mp3'
                    bitrate_in_kbps = 128
                    def download(self, path):
                        if track.fail:
                            raise OSError('test')
                        Path(path).write_bytes(b'test data')
                return [Info()]

        class Client:
            me = SimpleNamespace(account=SimpleNamespace(uid=42))
            track = Track()
            def albums_with_tracks(self, album_id):
                return SimpleNamespace(track_count=1, volumes=[[self.track]])

        def wait_for_worker(window):
            limit = time.monotonic() + 10
            while window.thread is not None and time.monotonic() < limit:
                self.app.processEvents()
                time.sleep(0.01)
            self.app.processEvents()
            self.assertIsNone(window.thread)

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            state_path = Path(root) / 'state.json'
            store = WorkStore(state_path)
            client = Client()
            album = Collection('album', 'Test', '123')
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            window.client = client
            window.playlists = [album]
            plan = build_plan(client, album, root)
            with patch.object(application.QDialog, 'exec', return_value=application.QDialog.DialogCode.Accepted):
                window.confirm_plans([plan], root, volume_identity(root))
            wait_for_worker(window)
            self.assertEqual(len(WorkStore(state_path).snapshot()['errors']), 1)
            self.assertIsNone(WorkStore(state_path).snapshot()['active'])
            window.close()

            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=WorkStore(state_path)):
                resumed = application.Window()
            resumed.client = client
            resumed.playlists = [album]
            resumed.refresh_work_state()
            self.assertTrue(resumed.retry_button.isEnabled())
            client.track.fail = False
            resumed.retry_failed()
            wait_for_worker(resumed)
            self.assertEqual(WorkStore(state_path).snapshot()['errors'], [])
            resumed.close()

    def test_progress_events_reach_panel_for_streamed_track(self):
        from yandex_music import DownloadInfo

        info = DownloadInfo('mp3', 128, False, False, 'https://invalid.example/info', False,
                            client=SimpleNamespace(request=SimpleNamespace(proxies=None)))
        info.direct_link = 'https://invalid.example/audio'
        class Track:
            id = 1
            title = 'Test'
            artists = [SimpleNamespace(name='Artist')]
            albums = []
            def get_download_info(self):
                return [info]
        class Client:
            me = SimpleNamespace(account=SimpleNamespace(uid=42))
            def albums_with_tracks(self, album_id):
                return SimpleNamespace(track_count=1, volumes=[[Track()]])
        class Response:
            headers = {'Content-Length': '6'}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def raise_for_status(self):
                pass
            def iter_content(self, chunk_size):
                yield b'abcdef'

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            store = WorkStore(Path(root) / 'state.json')
            client = Client()
            album = Collection('album', 'Test', '123')
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            window.client = client
            window.playlists = [album]
            plan = build_plan(client, album, root)
            with patch.object(application.QDialog, 'exec', return_value=application.QDialog.DialogCode.Accepted), \
                 patch('app.transfer.requests.get', return_value=Response()):
                window.confirm_plans([plan], root, volume_identity(root))
                deadline = time.monotonic() + 10
                while window.thread is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.app.processEvents()
            self.assertIsNone(window.thread)
            self.assertEqual(window.progress_panel.table.rowCount(), 0)
            self.assertEqual(window.progress_panel.bytes_received, 6)
            self.assertIn('1 из 1', window.progress_panel.summary.text())
            window.progress_panel.close()
            window.close()

    def test_selected_collection_check_shows_read_only_result(self):
        class Client:
            me = SimpleNamespace(account=SimpleNamespace(uid=42))
            def albums_with_tracks(self, album_id):
                return SimpleNamespace(track_count=1, volumes=[[SimpleNamespace(id=1, title='Test', artists=[])]])

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            store = WorkStore(Path(root) / 'state.json')
            client = Client()
            album = Collection('album', 'Test', '123')
            folder = build_plan(client, album, root)['folder']
            folder.mkdir()
            track = folder / 'test.mp3'
            track.write_bytes(b'test data')
            write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': track.name},
                                                       'fingerprints': {'1:1': digest(track)}})
            before = {item.name: item.read_bytes() for item in folder.iterdir()}
            local_only = Path(root) / 'Только локальная папка'
            local_only.mkdir()
            write_json(local_only / '.ympm-index.json', {'version': 1, 'tracks': {'4:1': 'missing.mp3'}})
            (Path(root) / 'Посторонняя папка').mkdir()
            with patch.object(application, 'load_settings', return_value={}), \
                 patch.object(application, 'load_token', return_value=None), \
                 patch.object(application, 'WorkStore', return_value=store):
                window = application.Window()
            window.client = client
            window.playlists = [album]
            window.list.addTopLevelItem(application.QTreeWidgetItem(['Test']))
            window.path.setText(root)
            for selected in (True, False):
                window.list.topLevelItem(0).setSelected(selected)
                with patch.object(window, 'show_verification') as show:
                    window.verify_selected()
                    deadline = time.monotonic() + 10
                    while window.thread is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.01)
                    self.app.processEvents()
                    show.assert_called_once()
                    result = show.call_args.args[0]
                    self.assertIn('контрольные суммы всех файлов совпадают', result)
                    self.assertEqual(local_only.name in result, not selected)
                    self.assertNotIn('Посторонняя папка', result)
                    if not selected:
                        self.assertIn('ОТСУТСТВУЕТ:', result)
                        self.assertIn('Состав с Яндекс Музыкой не сверялся', result)
            self.assertEqual({item.name: item.read_bytes() for item in folder.iterdir()}, before)
            window.close()
