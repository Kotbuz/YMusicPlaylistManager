"""Проверки параллельной записи на локальных тестовых данных."""

import importlib.util
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.collections import Collection
from app.sync import build_plan, read_index

CAN_RUN = bool(importlib.util.find_spec('yandex_music') and importlib.util.find_spec('mutagen'))
if CAN_RUN:
    from app.download import save_playlist


class Counter:
    def __init__(self, barrier=None, cancel=None):
        self.lock = threading.Lock()
        self.barrier = barrier
        self.cancel = cancel
        self.current = 0
        self.maximum = 0
        self.started = []


class Track:
    def __init__(self, identifier, counter, fail=False):
        self.id = identifier
        self.title = 'Identical title'
        self.artists = [SimpleNamespace(name='Artist')]
        self.albums = []
        self.counter = counter
        self.fail = fail

    def get_download_info(self):
        track = self
        class Info:
            codec = 'mp3'
            bitrate_in_kbps = 128
            def download(self, path):
                counter = track.counter
                with counter.lock:
                    counter.current += 1
                    counter.maximum = max(counter.maximum, counter.current)
                    counter.started.append(track.id)
                try:
                    if counter.barrier:
                        counter.barrier.wait(timeout=5)
                    else:
                        time.sleep(0.03)
                    if track.fail:
                        if counter.cancel:
                            counter.cancel.wait(timeout=5)
                        raise OSError('Тестовая ошибка')
                    Path(path).write_bytes(f'test {track.id}'.encode())
                    if counter.cancel:
                        counter.cancel.set()
                finally:
                    with counter.lock:
                        counter.current -= 1
        return [Info()]


class Client:
    me = SimpleNamespace(account=SimpleNamespace(uid=42))
    def __init__(self, tracks):
        self.tracks = tracks
    def albums_with_tracks(self, album_id):
        return SimpleNamespace(track_count=len(self.tracks), volumes=[self.tracks])


@unittest.skipUnless(CAN_RUN, 'Не установлены зависимости приложения')
class ParallelTests(unittest.TestCase):
    def test_three_downloads_overlap_and_names_do_not_collide(self):
        counter = Counter(threading.Barrier(3))
        client = Client([Track(i, counter) for i in range(1, 4)])
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            callbacks = []
            coordinator = threading.get_ident()
            def on_result(key, status, reason):
                callbacks.append((key, status, threading.get_ident()))
            result = save_playlist(client, album, root, lambda _: None, plan['keys'],
                                   parallelism=3, on_track_result=on_result)
            self.assertFalse(result.failed_keys)
            self.assertEqual(counter.maximum, 3)
            self.assertEqual(len(callbacks), 3)
            self.assertTrue(all(status == 'success' and thread == coordinator for _, status, thread in callbacks))
            index = read_index(plan['folder'])
            self.assertEqual(len(set(name.casefold() for name in index['tracks'].values())), 3)
            self.assertEqual(build_plan(client, album, root)['existing'], 3)
            self.assertFalse((plan['folder'] / '.ympm-operation.json').exists())

    def test_parallelism_one_processes_tracks_sequentially(self):
        counter = Counter()
        client = Client([Track(i, counter) for i in range(1, 4)])
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            result = save_playlist(client, album, root, lambda _: None, plan['keys'], parallelism=1)
            self.assertFalse(result.failed_keys)
            self.assertEqual(counter.maximum, 1)

    def test_failure_does_not_block_other_tracks_and_retry_is_selective(self):
        counter = Counter(threading.Barrier(3))
        tracks = [Track(i, counter, fail=(i == 1)) for i in range(1, 4)]
        client = Client(tracks)
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            result = save_playlist(client, album, root, lambda _: None, plan['keys'], parallelism=3)
            self.assertEqual(result.failed_keys, {'1:1'})
            self.assertEqual(build_plan(client, album, root)['existing'], 2)
            tracks[0].fail = False
            counter.barrier = None
            result = save_playlist(client, album, root, lambda _: None, plan['keys'], only_keys=result.failed_keys, parallelism=3)
            self.assertFalse(result.failed_keys)
            self.assertEqual(counter.started.count(1), 2)
            self.assertEqual(counter.started.count(2), 1)
            self.assertEqual(counter.started.count(3), 1)
            self.assertEqual(build_plan(client, album, root)['existing'], 3)

    def test_cancellation_drains_workers_and_does_not_start_fourth_track(self):
        cancel = threading.Event()
        counter = Counter(threading.Barrier(3), cancel)
        client = Client([Track(i, counter) for i in range(1, 5)])
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            result = save_playlist(client, album, root, lambda _: None, plan['keys'], cancel=cancel, parallelism=3)
            self.assertTrue(result.cancelled)
            self.assertEqual(set(counter.started), {1, 2, 3})
            self.assertFalse(result.failed_keys)
            self.assertFalse(list(plan['folder'].glob('*.mp3')))
            self.assertFalse(list(plan['folder'].glob('.ympm-*.tmp')))

    def test_error_during_cancellation_is_recorded(self):
        cancel = threading.Event()
        counter = Counter(threading.Barrier(3), cancel)
        client = Client([Track(1, counter, fail=True), Track(2, counter), Track(3, counter)])
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            recorded = []
            result = save_playlist(client, album, root, lambda _: None, plan['keys'], cancel=cancel,
                                   parallelism=3, on_track_result=lambda key, status, reason: recorded.append((key, status)))
            self.assertTrue(result.cancelled)
            self.assertEqual(result.failed_keys, {'1:1'})
            self.assertIn(('1:1', 'failed'), recorded)

    def test_journal_survives_write_failure_and_other_temporaries_are_cleaned(self):
        from unittest.mock import patch
        counter = Counter(threading.Barrier(3))
        client = Client([Track(i, counter) for i in range(1, 4)])
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            with patch('app.download.os.rename', side_effect=OSError('тестовый сбой')):
                result = save_playlist(client, album, root, lambda _: None, plan['keys'], parallelism=3)
            self.assertEqual(len(result.failed_keys), 1)
            self.assertTrue((plan['folder'] / '.ympm-operation.json').exists())
            self.assertEqual(len(list(plan['folder'].glob('.ympm-*.tmp'))), 1)
            # После восстановления индекса сохранён один корректный файл.
            recovered = build_plan(client, album, root)
            self.assertEqual(recovered['existing'], 1)

    def test_real_client_gets_separate_instance_per_worker(self):
        from unittest.mock import patch
        counter = Counter(threading.Barrier(3))
        tracks = {i: Track(i, counter) for i in range(1, 4)}

        class FakeYandexClient:
            me = SimpleNamespace(account=SimpleNamespace(uid=42))
            created = []
            used = []
            def __init__(self, token=None, base_url=None, language='ru'):
                self.token = token
                self.base_url = base_url
                self.language = language
                self.created.append(self)
            def albums_with_tracks(self, album_id):
                return SimpleNamespace(track_count=3, volumes=[list(tracks.values())])
            def tracks(self, identifier):
                self.used.append(self)
                return [tracks[int(identifier)]]

        client = FakeYandexClient(token='test-token', base_url='https://invalid.example')
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            with patch('yandex_music.Client', FakeYandexClient):
                result = save_playlist(client, album, root, lambda _: None, plan['keys'], parallelism=3)
            self.assertFalse(result.failed_keys)
            self.assertEqual(counter.maximum, 3)
            self.assertEqual(len({id(instance) for instance in FakeYandexClient.used}), 3)
            self.assertTrue(all(instance is not client for instance in FakeYandexClient.used))

    def test_rate_limit_stops_new_downloads_and_preserves_reason(self):
        barrier = threading.Barrier(3)
        release = threading.Event()
        started = []
        lock = threading.Lock()
        NetworkError = type('NetworkError', (Exception,), {})

        class LimitedTrack(Track):
            def get_download_info(self):
                track = self
                class Info:
                    codec = 'mp3'
                    bitrate_in_kbps = 128
                    def download(self, path):
                        with lock:
                            started.append(track.id)
                        barrier.wait(timeout=5)
                        if track.id == 1:
                            raise NetworkError("Unknown HTTPError (429): b'Concurrency limit exceeded'")
                        release.wait(timeout=5)
                        Path(path).write_bytes(b'test data')
                return [Info()]

        counter = Counter()
        client = Client([LimitedTrack(i, counter) for i in range(1, 5)])
        album = Collection('album', 'Test', '123')
        recorded = []
        def result_callback(key, status, reason):
            if status == 'failed':
                recorded.append(reason)
                release.set()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            result = save_playlist(client, album, root, lambda _: None, plan['keys'],
                                   parallelism=3, on_track_result=result_callback)
            self.assertEqual(set(started), {1, 2, 3})
            self.assertEqual(result.failed_keys, {'1:1'})
            self.assertEqual(recorded[0]['code'], 'rate_limit')
            self.assertIn('1–2', recorded[0]['advice'])
            self.assertLess(len(result.attempted_keys), 4)
