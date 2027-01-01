import json

import pytest

from app.integrity import digest, recover_operation
from app.naming import recover_rename, write_json
from app.shuffle import apply_shuffle, build_shuffle_plan, name_for_new_file
from app.sync import read_index


def collection(folder):
    folder.mkdir(exist_ok=True)
    (folder / 'One.mp3').write_bytes(b'one')
    (folder / 'Two.mp3').write_bytes(b'two')
    (folder / 'foreign.mp3').write_bytes(b'foreign')
    index = {'version': 1, 'tracks': {'1:1': 'One.mp3', '2:1': 'Two.mp3'},
             'fingerprints': {'1:1': digest(folder / 'One.mp3'), '2:1': digest(folder / 'Two.mp3')}}
    write_json(folder / '.ympm-index.json', index)
    return index


def test_shuffle_repeatedly_and_keep_foreign_file(tmp_path):
    collection(tmp_path)
    plan = build_shuffle_plan(tmp_path)
    assert len(plan['entries']) == 2
    assert apply_shuffle(plan) == 2
    index = read_index(tmp_path)
    assert index['shuffle'] is True
    assert len(set(index['shuffle_prefixes'].values())) == 2
    first_names = set(index['tracks'].values())
    assert (tmp_path / 'foreign.mp3').read_bytes() == b'foreign'
    assert apply_shuffle(build_shuffle_plan(tmp_path)) == 2
    again = read_index(tmp_path)
    assert first_names.isdisjoint(set(again['tracks'].values()))
    assert all(name.count(' - ') == 1 for name in again['tracks'].values())
    assert all((tmp_path / name).is_file() for name in again['tracks'].values())


def test_changed_and_unverified_files_not_renamed(tmp_path):
    index = collection(tmp_path)
    (tmp_path / 'One.mp3').write_bytes(b'modified')
    index['fingerprints'].pop('2:1')
    write_json(tmp_path / '.ympm-index.json', index)
    plan = build_shuffle_plan(tmp_path)
    assert not plan['entries'] and len(plan['skipped']) == 2
    assert apply_shuffle(plan) == 0
    assert (tmp_path / 'One.mp3').read_bytes() == b'modified'


def test_changed_file_after_preview_blocks_all_renames(tmp_path):
    collection(tmp_path)
    plan = build_shuffle_plan(tmp_path)
    (tmp_path / 'One.mp3').write_bytes(b'modified')
    with pytest.raises(ValueError, match='изменились'):
        apply_shuffle(plan)
    assert (tmp_path / 'Two.mp3').exists()


def test_recover_rename_restores_prefix_mapping(tmp_path):
    index = collection(tmp_path)
    plan = build_shuffle_plan(tmp_path)
    item = plan['entries'][0]
    index['shuffle'] = True
    write_json(tmp_path / '.ympm-index.json', index)
    write_json(tmp_path / '.ympm-rename.json', item)
    (tmp_path / item['old']).rename(tmp_path / item['new'])
    recover_rename(tmp_path, index)
    actual = read_index(tmp_path)
    assert actual['tracks'][item['key']] == item['new']
    assert actual['shuffle_prefixes'][item['key']] == item['prefix']
    assert len(build_shuffle_plan(tmp_path)['entries']) == 2


def test_new_prefix_and_addition_recovery(tmp_path):
    index = collection(tmp_path)
    apply_shuffle(build_shuffle_plan(tmp_path))
    index = read_index(tmp_path)
    name, prefix = name_for_new_file(tmp_path, 'New', index)
    assert prefix not in index['shuffle_prefixes'].values()
    path = tmp_path / name
    path.write_bytes(b'new')
    write_json(tmp_path / '.ympm-operation.json', {'kind': 'add', 'key': '3:1', 'name': name,
              'temp': '.ympm-abc.tmp', 'digest': digest(path), 'prefix': prefix})
    recover_operation(tmp_path, index)
    assert read_index(tmp_path)['shuffle_prefixes']['3:1'] == prefix
