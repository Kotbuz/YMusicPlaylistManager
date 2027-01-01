from types import SimpleNamespace
import threading

import pytest

from app.naming import write_json
from app.integrity import digest
from app.sync import apply_deletions, build_plan


class Client:
    def __init__(self, ids, count=None):
        self.ids = ids
        self.count = count
        self.me = SimpleNamespace(account=SimpleNamespace(uid=42))

    def users_playlists(self, kind, owner):
        return SimpleNamespace(tracks=[SimpleNamespace(id=i) for i in self.ids],
                               track_count=len(self.ids) if self.count is None else self.count)


@pytest.fixture
def setup_collection(tmp_path):
    playlist = SimpleNamespace(title='Test', kind=1, owner=SimpleNamespace(uid=42))
    folder = tmp_path / 'Test [42-1]'
    folder.mkdir()
    (folder / 'old.mp3').write_bytes(b'old')
    (folder / 'keep.mp3').write_bytes(b'keep')
    (folder / 'foreign.mp3').write_bytes(b'foreign')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': 'old.mp3', '2:1': 'keep.mp3'},
               'fingerprints': {'1:1': digest(folder / 'old.mp3'), '2:1': digest(folder / 'keep.mp3')}})
    return playlist, folder


def test_delete_only_indexed_and_removed(tmp_path, setup_collection):
    playlist, folder = setup_collection
    client = Client([2, 3])
    plan = build_plan(client, playlist, tmp_path)
    assert plan['add'] == 1 and plan['existing'] == 1
    assert [entry['name'] for entry in plan['deletes']] == ['old.mp3']
    assert apply_deletions(client, plan) == ['old.mp3']
    assert not (folder / 'old.mp3').exists()
    assert (folder / 'foreign.mp3').read_bytes() == b'foreign'
    assert '1:1' not in __import__('json').loads((folder / '.ympm-index.json').read_text(encoding='utf-8'))['tracks']


def test_incomplete_playlist_never_produces_plan(tmp_path, setup_collection):
    playlist, folder = setup_collection
    with pytest.raises(ValueError, match='полноту'):
        build_plan(Client([2], count=3), playlist, tmp_path)
    assert (folder / 'old.mp3').exists()


def test_stale_playlist_or_changed_file_blocks_deletion(tmp_path, setup_collection):
    playlist, folder = setup_collection
    client = Client([2])
    plan = build_plan(client, playlist, tmp_path)
    client.ids = [1, 2]
    with pytest.raises(ValueError, match='Плейлист изменился'):
        apply_deletions(client, plan)
    client.ids = [2]
    (folder / 'old.mp3').write_bytes(b'changed')
    with pytest.raises(ValueError, match='Файл изменился'):
        apply_deletions(client, plan)
    assert (folder / 'old.mp3').exists()


def test_duplicate_track_conflict_does_not_delete(tmp_path, setup_collection):
    playlist, folder = setup_collection
    (folder / 'old2.mp3').write_bytes(b'other occurrence')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': 'old.mp3', '1:2': 'old2.mp3'}})
    plan = build_plan(Client([1]), playlist, tmp_path)
    assert not plan['deletes']
    assert plan['conflicts']


def test_cancel_before_deletion_preserves_files(tmp_path, setup_collection):
    from app.control import OperationCancelled
    playlist, folder = setup_collection
    client = Client([2])
    plan = build_plan(client, playlist, tmp_path)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(OperationCancelled):
        apply_deletions(client, plan, cancel=cancel)
    assert (folder / 'old.mp3').read_bytes() == b'old'
