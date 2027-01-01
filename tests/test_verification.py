import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.collections import Collection
from app.control import OperationCancelled
from app.integrity import digest
from app.naming import write_json
from app.sync import location
from app.verification import format_verification, verify_collection


class Client:
    me = SimpleNamespace(account=SimpleNamespace(uid=42))
    def __init__(self, tracks):
        self.tracks = tracks
    def albums_with_tracks(self, album_id):
        return SimpleNamespace(track_count=len(self.tracks), volumes=[self.tracks])
    def users_likes_tracks(self):
        return SimpleNamespace(tracks=self.tracks)


def test_comparison_checks_files_without_changing_anything(tmp_path):
    tracks = [SimpleNamespace(id=n, title=f'Песня {n}', artists=[]) for n in (1, 2, 3, 4, 5)]
    client = Client(tracks)
    album = Collection('album', 'Альбом', '123')
    _, folder = location(client, album, tmp_path)
    folder.mkdir()
    (folder / 'ok.mp3').write_bytes(b'ok')
    (folder / 'changed.mp3').write_bytes(b'changed')
    (folder / 'unverified.mp3').write_bytes(b'legacy')
    (folder / 'extra.mp3').write_bytes(b'extra')
    write_json(folder / '.ympm-index.json', {'version': 1,
        'tracks': {'1:1': 'ok.mp3', '2:1': 'changed.mp3', '3:1': 'unverified.mp3',
                   '5:1': 'missing.mp3', '9:1': 'extra.mp3'},
        'fingerprints': {'1:1': digest(folder / 'ok.mp3'), '2:1': '0' * 64}})
    (folder / '.ympm-operation.json').write_text('unfinished', encoding='utf-8')
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    result = verify_collection(client, album, tmp_path)
    assert result['verified'] == 1
    assert len(result['missing']) == len(result['changed']) == len(result['unverified']) == 1
    assert len(result['unmatched']) == 1
    assert result['extra'] == ['extra.mp3']
    assert 'незавершённая' in result['warnings'][0]
    assert 'Песня 2' in format_verification(result)
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before


def test_absent_index_is_not_mistaken_for_missing_user_files(tmp_path):
    client = Client([SimpleNamespace(id=1)])
    album = Collection('album', 'Test', '1')
    _, folder = location(client, album, tmp_path)
    folder.mkdir()
    (folder / 'user-file.mp3').write_bytes(b'foreign')
    result = verify_collection(client, album, tmp_path)
    assert not result['missing'] and len(result['unverified']) == 1
    assert 'Индекс приложения отсутствует' in result['warnings'][0]
    assert not (folder / '.ympm-index.json').exists()


def test_likes_does_not_claim_completeness(tmp_path):
    client = Client([SimpleNamespace(id=1)])
    likes = Collection('likes', 'Мне нравится', 'likes')
    result = verify_collection(client, likes, tmp_path)
    assert not result['complete']
    assert 'Полнота' in result['warnings'][0]


def test_cancellation_stops_before_reading(tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(OperationCancelled):
        verify_collection(Client([]), Collection('album', 'Test', '1'), tmp_path, cancel)


def test_incomplete_album_never_declares_synchronized(tmp_path):
    client = Client([])
    client.albums_with_tracks = lambda album_id: SimpleNamespace(track_count=3, volumes=[[SimpleNamespace(id=1)]])
    with pytest.raises(ValueError, match='полноту'):
        verify_collection(client, Collection('album', 'Test', '1'), tmp_path)


def test_stale_index_entry_is_not_reported_as_existing_file(tmp_path):
    client = Client([])
    album = Collection('album', 'Test', '1')
    _, folder = location(client, album, tmp_path)
    folder.mkdir()
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': 'missing.mp3'}})
    result = verify_collection(client, album, tmp_path)
    assert not result['extra']
    assert 'файл отсутствует' in result['unverified'][0]
