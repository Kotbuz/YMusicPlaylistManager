import json

import pytest

from app.naming import available_name, migrate_names, recover_rename, write_json


def test_existing_names_and_index_reservations(tmp_path):
    (tmp_path / 'Artist - Track.mp3').write_bytes(b'other')
    index = {'tracks': {'2:1': 'Artist - Track (2).mp3'}}
    assert available_name(tmp_path, 'Artist - Track', index) == 'Artist - Track (3).mp3'


def test_migration_renames_and_preserves_unmanaged_files(tmp_path):
    old1 = 'Artist - Track [123-1].mp3'
    old2 = 'Artist - Track [456-1].mp3'
    (tmp_path / old1).write_bytes(b'one')
    (tmp_path / old2).write_bytes(b'two')
    (tmp_path / 'Artist - Track.mp3').write_bytes(b'unmanaged')
    index = {'version': 1, 'tracks': {'123:1': old1, '456:1': old2}}
    write_json(tmp_path / '.ympm-index.json', index)

    assert migrate_names(tmp_path, index) == 2
    assert (tmp_path / 'Artist - Track.mp3').read_bytes() == b'unmanaged'
    assert (tmp_path / 'Artist - Track (2).mp3').read_bytes() == b'one'
    assert (tmp_path / 'Artist - Track (3).mp3').read_bytes() == b'two'
    assert json.loads((tmp_path / '.ympm-index.json').read_text(encoding='utf-8')) == index
    assert migrate_names(tmp_path, index) == 0


def test_recover_after_rename_before_index_update(tmp_path):
    old, new = 'Track [123-1].mp3', 'Track.mp3'
    index = {'version': 1, 'tracks': {'123:1': old}}
    (tmp_path / new).write_bytes(b'audio')
    write_json(tmp_path / '.ympm-rename.json', {'key': '123:1', 'old': old, 'new': new})
    recover_rename(tmp_path, index)
    assert index['tracks']['123:1'] == new
    assert not (tmp_path / '.ympm-rename.json').exists()


def test_recovery_refuses_ambiguous_state(tmp_path):
    index = {'version': 1, 'tracks': {'123:1': 'old.mp3'}}
    (tmp_path / 'old.mp3').write_bytes(b'one')
    (tmp_path / 'new.mp3').write_bytes(b'two')
    write_json(tmp_path / '.ympm-rename.json', {'key': '123:1', 'old': 'old.mp3', 'new': 'new.mp3'})
    with pytest.raises(ValueError):
        recover_rename(tmp_path, index)
    assert (tmp_path / 'new.mp3').read_bytes() == b'two'
