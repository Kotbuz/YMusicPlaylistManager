from types import SimpleNamespace

import pytest

from app.integrity import begin_operation, digest, recover_operation
from app.naming import write_json
from app.sync import build_plan, establish_baselines, read_index


class Client:
    me = SimpleNamespace(account=SimpleNamespace(uid=42))

    def users_playlists(self, kind, owner):
        return SimpleNamespace(tracks=[], track_count=0)


def test_legacy_file_requires_explicit_baseline(tmp_path):
    folder = tmp_path / 'Test [42-1]'
    folder.mkdir()
    (folder / 'old.mp3').write_bytes(b'old')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': 'old.mp3'}})
    playlist = SimpleNamespace(title='Test', kind=1, owner=SimpleNamespace(uid=42))
    plan = build_plan(Client(), playlist, tmp_path)
    assert not plan['deletes'] and len(plan['legacy']) == 1
    assert establish_baselines(plan) == 1
    assert len(build_plan(Client(), playlist, tmp_path)['deletes']) == 1
    (folder / 'old.mp3').write_bytes(b'changed')
    changed = build_plan(Client(), playlist, tmp_path)
    assert not changed['deletes'] and 'изменён' in changed['conflicts'][0]


def test_recover_delete_updates_index_without_touching_other_files(tmp_path):
    index = {'version': 1, 'tracks': {'1:1': 'old.mp3'}, 'fingerprints': {'1:1': 'a' * 64}}
    write_json(tmp_path / '.ympm-index.json', index)
    begin_operation(tmp_path, {'kind': 'delete', 'key': '1:1', 'name': 'old.mp3', 'digest': 'a' * 64})
    (tmp_path / 'foreign.mp3').write_bytes(b'untouched')
    recover_operation(tmp_path, index)
    assert not read_index(tmp_path)['tracks']
    assert (tmp_path / 'foreign.mp3').read_bytes() == b'untouched'


def test_recover_completed_add_and_reject_modified_file(tmp_path):
    index = {'version': 1, 'tracks': {}}
    path = tmp_path / 'track.mp3'
    path.write_bytes(b'audio')
    checksum = digest(path)
    begin_operation(tmp_path, {'kind': 'add', 'key': '1:1', 'name': path.name,
                               'temp': '.ympm-123.tmp', 'digest': checksum})
    recover_operation(tmp_path, index)
    assert read_index(tmp_path)['fingerprints']['1:1'] == checksum
    begin_operation(tmp_path, {'kind': 'delete', 'key': '1:1', 'name': path.name, 'digest': checksum})
    path.write_bytes(b'modified')
    with pytest.raises(ValueError, match='изменён'):
        recover_operation(tmp_path, index)
    assert path.read_bytes() == b'modified'


def test_unfinished_delete_needs_new_confirmation(tmp_path):
    path = tmp_path / 'old.mp3'
    path.write_bytes(b'audio')
    checksum = digest(path)
    index = {'version': 1, 'tracks': {'1:1': path.name}, 'fingerprints': {'1:1': checksum}}
    begin_operation(tmp_path, {'kind': 'delete', 'key': '1:1', 'name': path.name, 'digest': checksum})
    assert 'отменено' in recover_operation(tmp_path, index)
    assert path.exists() and not (tmp_path / '.ympm-operation.json').exists()


def test_recover_staged_add_without_downloading_again(tmp_path):
    staged = tmp_path / '.ympm-123.tmp'
    staged.write_bytes(b'audio')
    checksum = digest(staged)
    index = {'version': 1, 'tracks': {}}
    begin_operation(tmp_path, {'kind': 'add', 'key': '1:1', 'name': 'track.mp3',
                               'temp': staged.name, 'digest': checksum})
    recover_operation(tmp_path, index)
    assert (tmp_path / 'track.mp3').read_bytes() == b'audio'
    assert read_index(tmp_path)['tracks']['1:1'] == 'track.mp3'


def test_baseline_refuses_file_changed_after_preview(tmp_path):
    folder = tmp_path / 'Test [42-1]'
    folder.mkdir()
    file = folder / 'old.mp3'
    file.write_bytes(b'old')
    write_json(folder / '.ympm-index.json', {'version': 1, 'tracks': {'1:1': file.name}})
    playlist = SimpleNamespace(title='Test', kind=1, owner=SimpleNamespace(uid=42))
    plan = build_plan(Client(), playlist, tmp_path)
    file.write_bytes(b'modified')
    with pytest.raises(ValueError, match='изменился'):
        establish_baselines(plan)
    assert 'fingerprints' not in read_index(folder)
