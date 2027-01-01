from types import SimpleNamespace as Obj

import pytest

from app.collections import Collection, fetch_collection
from app.integrity import digest
from app.naming import write_json
from app.sync import apply_deletions, build_plan, keys_from_playlist, location


class Client:
    me = Obj(account=Obj(uid=42))

    def __init__(self):
        self.likes = [Obj(id=2)]
        self.album = Obj(track_count=2, volumes=[[Obj(id=1), Obj(id=2)]])

    def users_likes_tracks(self):
        return Obj(tracks=self.likes)

    def albums_with_tracks(self, album_id):
        return self.album


def test_favorites_additions_but_never_delete_without_verified_total(tmp_path):
    client = Client()
    collection = Collection('likes', 'Мне нравится', 'likes')
    _, folder = location(client, collection, tmp_path)
    folder.mkdir()
    file = folder / 'old.mp3'
    file.write_bytes(b'old')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': file.name},
               'fingerprints': {'1:1': digest(file)}})
    plan = build_plan(client, collection, tmp_path)
    assert plan['add'] == 1 and not plan['deletes']
    assert not plan['allow_deletions'] and 'полнота' in plan['conflicts'][0]
    assert [entry['name'] for entry in plan['review_deletes']] == ['old.mp3']
    assert file.exists()


def test_favorites_manual_deletion_requires_selection_and_rechecks(tmp_path):
    client = Client()
    collection = Collection('likes', 'Мне нравится', 'likes')
    _, folder = location(client, collection, tmp_path)
    folder.mkdir()
    file = folder / 'old.mp3'
    file.write_bytes(b'old')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': file.name},
               'fingerprints': {'1:1': digest(file)}})
    plan = build_plan(client, collection, tmp_path)
    assert apply_deletions(client, plan) == [] and file.exists()
    plan['deletes'] = list(plan['review_deletes'])
    client.likes = [Obj(id=1), Obj(id=2)]
    with pytest.raises(ValueError, match='Плейлист изменился'):
        apply_deletions(client, plan)
    client.likes = [Obj(id=2)]
    file.write_bytes(b'changed')
    with pytest.raises(ValueError, match='Файл изменился'):
        apply_deletions(client, plan)
    assert file.read_bytes() == b'changed'
    file.write_bytes(b'old')
    plan = build_plan(client, collection, tmp_path)
    plan['deletes'] = list(plan['review_deletes'])
    assert apply_deletions(client, plan) == ['old.mp3']
    assert not file.exists()


def test_favorites_modified_file_not_offered_for_manual_deletion(tmp_path):
    client = Client()
    collection = Collection('likes', 'Мне нравится', 'likes')
    _, folder = location(client, collection, tmp_path)
    folder.mkdir()
    file = folder / 'changed.mp3'
    file.write_bytes(b'changed')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': file.name},
               'fingerprints': {'1:1': 'a' * 64}})
    plan = build_plan(client, collection, tmp_path)
    assert not plan['review_deletes'] and not plan['deletes']


def test_album_full_tracks_and_incomplete_album(tmp_path):
    client = Client()
    album = Collection('album', 'Исполнитель — Альбом', '123')
    full, deletion_allowed = fetch_collection(client, album, 42)
    assert deletion_allowed and keys_from_playlist(full) == ['1:1', '2:1']
    assert full.tracks[0].fetch_track().id == 1
    assert location(client, album, tmp_path)[1].name.endswith('[album-123]')
    client.album.track_count = 3
    with pytest.raises(ValueError, match='полноту'):
        build_plan(client, album, tmp_path)


def test_missing_likes_and_incomplete_volume_are_rejected():
    client = Client()
    client.users_likes_tracks = lambda: None
    with pytest.raises(ValueError):
        fetch_collection(client, Collection('likes', 'Мне нравится', 'likes'), 42)
    client.album.volumes = [[Obj(id=1), None]]
    with pytest.raises(ValueError):
        fetch_collection(client, Collection('album', 'Альбом', '1'), 42)
