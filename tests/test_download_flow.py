"""Проверки отмены и повтора на локальных тестовых данных без сети."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

try:
    from app.main import save_playlist
except ModuleNotFoundError:
    save_playlist = None

from app.collections import Collection
from app.sync import build_plan
from app.work_state import WorkStore, describe_collection
from app.volume import volume_identity


class Info:
    codec = 'mp3'
    bitrate_in_kbps = 128

    def __init__(self, track):
        self.track = track

    def download(self, path):
        self.track.calls += 1
        if self.track.fail:
            raise OSError('Тестовая ошибка записи')
        Path(path).write_bytes(b'test data')
        if self.track.cancel:
            self.track.cancel.set()


class Track:
    def __init__(self, track_id, fail=False, cancel=None):
        self.id = track_id
        self.title = f'Test {track_id}'
        self.artists = [SimpleNamespace(name='Artist')]
        self.albums = []
        self.fail = fail
        self.cancel = cancel
        self.calls = 0

    def get_download_info(self):
        return [Info(self)]


class Client:
    me = SimpleNamespace(account=SimpleNamespace(uid=42))

    def __init__(self, tracks):
        self.tracks = tracks

    def albums_with_tracks(self, album_id):
        return SimpleNamespace(track_count=len(self.tracks), volumes=[self.tracks])


@unittest.skipIf(save_playlist is None, 'Не установлен PySide6')
class DownloadFlowTests(unittest.TestCase):
    def test_unavailable_tracks_are_skipped_and_existing_copy_is_preserved(self):
        from yandex_music.exceptions import NotFoundError

        class RemovedTrack(Track):
            def get_download_info(self):
                raise NotFoundError()

        existing, unavailable, removed, working = Track(1), Track(2), RemovedTrack(3), Track(4)
        client = Client([existing])
        album = Collection('album', 'Test', '1')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            save_playlist(client, album, root, lambda _: None)
            existing.available = unavailable.available = False
            client.tracks = [existing, unavailable, removed, working]
            statuses = {}
            result = save_playlist(client, album, root, lambda _: None, on_track_result=
                                   lambda key, status, _: statuses.update({key: status}))
            self.assertEqual(statuses, {'1:1': 'success', '2:1': 'unavailable',
                                        '3:1': 'unavailable', '4:1': 'success'})
            self.assertFalse(result.failed_keys)
            self.assertIn('недоступно: 2', result.summary)
            self.assertEqual((existing.calls, unavailable.calls, working.calls), (1, 0, 1))
            self.assertEqual(build_plan(client, album, root)['existing'], 2)

    def test_retry_only_failed_track(self):
        first, second = Track(1, fail=True), Track(2)
        client = Client([first, second])
        album = Collection('album', 'Test', '1')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            keys = build_plan(client, album, root)['keys']
            messages = []
            result = save_playlist(client, album, root, messages.append, keys)
            self.assertTrue(any(message.startswith('Test · Сохранение: Artist — Test 1') for message in messages))
            self.assertEqual(result.failed_keys, {'1:1'})
            self.assertEqual((first.calls, second.calls), (1, 1))
            first.fail = False
            retry = save_playlist(client, album, root, lambda _: None, keys, only_keys=result.failed_keys)
            self.assertFalse(retry.failed_keys)
            self.assertEqual((first.calls, second.calls), (2, 1))
            self.assertEqual(build_plan(client, album, root)['existing'], 2)

    def test_cancel_during_download_does_not_commit_partial_file(self):
        cancel = threading.Event()
        first, second = Track(1, cancel=cancel), Track(2)
        client = Client([first, second])
        album = Collection('album', 'Test', '1')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            keys = build_plan(client, album, root)['keys']
            result = save_playlist(client, album, root, lambda _: None, keys, cancel=cancel, parallelism=1)
            self.assertTrue(result.cancelled)
            self.assertFalse(result.failed_keys)
            self.assertFalse(result.attempted_keys)
            self.assertEqual(second.calls, 0)
            folder = build_plan(client, album, root)['folder']
            self.assertFalse(list(folder.glob('*.mp3')))
            self.assertFalse((folder / '.ympm-operation.json').exists())

    def test_errors_and_job_survive_restart_and_clear_after_success(self):
        cancel = threading.Event()
        first, second = Track(1, fail=True), Track(2, cancel=cancel)
        client = Client([first, second])
        album = Collection('album', 'Test', '1')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            path = Path(root) / 'state.json'
            store = WorkStore(path)
            descriptor = describe_collection(client, album)
            volume = volume_identity(root)
            keys = build_plan(client, album, root)['keys']
            store.set_active(root, [descriptor], volume)
            def record(key, status, reason):
                store.record_result(descriptor, root, volume, keys, key, status, reason)
            result = save_playlist(client, album, root, lambda _: None, keys, cancel=cancel, on_track_result=record, parallelism=1)
            self.assertTrue(result.cancelled)
            restored = WorkStore(path)
            self.assertIsNotNone(restored.snapshot()['active'])
            self.assertEqual(restored.snapshot()['errors'][0]['tracks']['1:1']['technical'], 'OSError')
            cancel.clear()
            first.fail = False
            second.cancel = None
            save_playlist(client, album, root, lambda _: None, keys, cancel=cancel, on_track_result=record)
            self.assertEqual(WorkStore(path).snapshot()['errors'], [])
            restored.finish_active()
            self.assertIsNone(WorkStore(path).snapshot()['active'])
