"""Тесты потоковой передачи без сетевых запросов."""

import importlib.util
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

CAN_RUN = bool(importlib.util.find_spec('yandex_music') and importlib.util.find_spec('requests'))
if CAN_RUN:
    import requests
    from app.control import OperationCancelled
    from app.transfer import stream_download


class Response:
    def __init__(self, chunks, headers=None):
        self.chunks = chunks
        self.headers = headers or {}
        self.closed = False
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.closed = True
    def raise_for_status(self):
        pass
    def iter_content(self, chunk_size):
        yield from self.chunks


@unittest.skipUnless(CAN_RUN, 'Не установлены зависимости приложения')
class StreamTests(unittest.TestCase):
    def setUp(self):
        self.info = SimpleNamespace(direct_link='https://invalid.example/audio',
                                    client=SimpleNamespace(request=SimpleNamespace(proxies=None)))

    def test_known_size_and_unknown_size_are_reported(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            for headers, expected in [({'Content-Length': '6'}, 6), ({}, None)]:
                response = Response([b'abc', b'def'], headers)
                events = []
                def get(url, **kwargs):
                    self.assertTrue(kwargs['stream'])
                    self.assertEqual(kwargs['headers']['Accept-Encoding'], 'identity')
                    return response
                target = Path(root) / 'track.tmp'
                stream_download(self.info, target, None, lambda count, size: events.append((count, size)), get)
                self.assertEqual(target.read_bytes(), b'abcdef')
                self.assertEqual(events[0], (0, expected))
                self.assertEqual(events[-1], (6, expected))
                self.assertTrue(response.closed)

    def test_short_response_is_not_accepted(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            response = Response([b'abc'], {'Content-Length': '7'})
            with self.assertRaisesRegex(OSError, 'не полностью'):
                stream_download(self.info, Path(root) / 'track.tmp', None, lambda *_: None,
                                lambda *args, **kwargs: response)
            self.assertTrue(response.closed)

    def test_cancellation_between_chunks_stops_transfer(self):
        event = threading.Event()
        def chunks():
            yield b'abc'
            event.set()
            yield b'def'
        response = Response(chunks())
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            with self.assertRaises(OperationCancelled):
                stream_download(self.info, Path(root) / 'track.tmp', event, lambda *_: None,
                                lambda *args, **kwargs: response)
            self.assertTrue(response.closed)

    def test_network_error_does_not_expose_link(self):
        def get(*args, **kwargs):
            raise requests.ConnectionError('https://secret.example/private')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            with self.assertRaises(OSError) as error:
                stream_download(self.info, Path(root) / 'track.tmp', None, lambda *_: None, get)
            self.assertNotIn('secret', str(error.exception))

    def test_http_429_survives_network_error_wrapping(self):
        from app.diagnostics import diagnose
        class Limited(Response):
            def raise_for_status(self):
                raise requests.HTTPError('private link', response=SimpleNamespace(status_code=429))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            with self.assertRaises(OSError) as caught:
                stream_download(self.info, Path(root) / 'track.tmp', None, lambda *_: None,
                                lambda *args, **kwargs: Limited([]))
        result = diagnose(caught.exception)
        self.assertEqual(result['code'], 'rate_limit')
        self.assertNotIn('private', str(result))

    def test_collection_save_streams_real_download_info_and_emits_events(self):
        from yandex_music import DownloadInfo
        from app.collections import Collection
        from app.download import save_playlist
        from app.sync import build_plan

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

        client = Client()
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            events = []
            response = Response([b'abc', b'def'], {'Content-Length': '6'})
            with patch('app.transfer.requests.get', return_value=response):
                result = save_playlist(client, album, root, lambda _: None, plan['keys'],
                                       on_transfer=events.append)
            self.assertFalse(result.failed_keys)
            self.assertTrue(any(event.get('bytes') == 6 and event.get('total') == 6 for event in events))
            self.assertEqual(events[-1]['phase'], 'done')
            self.assertEqual(build_plan(client, album, root)['existing'], 1)

    def test_cancelled_stream_does_not_commit_file(self):
        from yandex_music import DownloadInfo
        from app.collections import Collection
        from app.download import save_playlist
        from app.sync import build_plan

        cancel = threading.Event()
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
        def chunks():
            yield b'abc'
            cancel.set()
            yield b'def'

        client = Client()
        album = Collection('album', 'Test', '123')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plan = build_plan(client, album, root)
            events = []
            with patch('app.transfer.requests.get', return_value=Response(chunks(), {'Content-Length': '6'})):
                result = save_playlist(client, album, root, lambda _: None, plan['keys'], cancel=cancel,
                                       on_transfer=events.append)
            self.assertTrue(result.cancelled)
            self.assertFalse(result.failed_keys)
            self.assertEqual(events[-1]['phase'], 'cancelled')
            self.assertFalse(list(plan['folder'].glob('*.mp3')))
            self.assertFalse(list(plan['folder'].glob('.ympm-*.tmp')))
