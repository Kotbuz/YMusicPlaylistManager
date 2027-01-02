"""Автономная проверка собранного приложения без входа в аккаунт."""

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace


def run_check(report_path):
    report = {'ok': False, 'frozen': bool(getattr(sys, 'frozen', False))}
    try:
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        from PySide6.QtWidgets import QApplication, QDialogButtonBox
        import keyring
        import mutagen.id3
        import requests
        from yandex_music import Client
        import app.main as application
        from app.updates import current_version

        application.load_token = lambda: None
        application.load_settings = lambda: {'auto_update_check': False}
        app = QApplication.instance() or QApplication([])
        translator = application.install_russian(app)
        check_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
        if 'Да' not in check_buttons.button(QDialogButtonBox.StandardButton.Yes).text():
            raise RuntimeError('Не загружен русский перевод диалогов.')
        window = application.Window()
        if window.windowIcon().isNull():
            raise RuntimeError('Не удалось загрузить иконку приложения.')
        window.show()
        app.processEvents()
        backend = type(keyring.get_keyring()).__module__
        if os.name == 'nt' and backend != 'keyring.backends.Windows':
            raise RuntimeError(f'Не обнаружено хранилище Windows: {backend}')
        if not hasattr(Client, 'users_playlists_list') or not hasattr(mutagen.id3, 'ID3') or not requests:
            raise RuntimeError('Отсутствуют необходимые компоненты.')
        from app.collections import Collection
        from app.sync import build_plan

        class FakeInfo:
            codec = 'mp3'
            bitrate_in_kbps = 128

            def download(self, path):
                Path(path).write_bytes(b'LOCAL BUILD TEST DATA')

        class FakeTrack:
            id = 1
            title = 'Test'
            artists = [SimpleNamespace(name='Artist')]
            albums = []

            def get_download_info(self):
                return [FakeInfo()]

        class FakeClient:
            me = SimpleNamespace(account=SimpleNamespace(uid=42))

            def albums_with_tracks(self, album_id):
                return SimpleNamespace(track_count=1, volumes=[[FakeTrack()]])

        with tempfile.TemporaryDirectory(prefix='build-smoke-', dir=Path(report_path).parent) as root:
            client = FakeClient()
            collection = Collection('album', 'Test', '123')
            plan = build_plan(client, collection, root)
            result = application.save_playlist(client, collection, root, lambda _: None, plan['keys'])
            if result.failed_keys or build_plan(client, collection, root)['existing'] != 1:
                raise RuntimeError('Не прошла проверка записи тестового файла и индекса.')
        window.close()
        report.update(ok=True, keyring_backend=backend, gui='created', local_file_test='passed',
                      locale='ru', icon='loaded', version=current_version())
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['ok'] else 1
