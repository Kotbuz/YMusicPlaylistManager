import json
from types import SimpleNamespace

import pytest

from app.collections import Collection
from app.work_state import WorkStore, describe_collection, resolve_collection


def test_job_and_errors_survive_restart_until_success_or_clear(tmp_path):
    path = tmp_path / 'work-state.json'
    store = WorkStore(path)
    descriptor = {'type': 'album', 'id': '123', 'account': '42', 'title': 'Альбом'}
    volume = {'serial': '1', 'filesystem': 'FAT32'}
    store.set_active('M:\\Music', [descriptor], volume)
    store.record_result(descriptor, 'M:\\Music', volume, ['1:1', '2:1'], '1:1', 'failed', 'OSError')
    store.record_result(descriptor, 'M:\\Music', volume, ['1:1', '2:1'], '2:1', 'failed', 'ValueError')
    restarted = WorkStore(path)
    state = restarted.snapshot()
    assert state['active']['collections'] == [descriptor]
    assert state['errors'][0]['tracks'] == {'1:1': 'OSError', '2:1': 'ValueError'}
    restarted.finish_active()
    assert len(WorkStore(path).snapshot()['errors']) == 1
    restarted.record_result(descriptor, 'M:\\Music', volume, ['1:1', '2:1'], '1:1', 'success')
    assert WorkStore(path).snapshot()['errors'][0]['tracks'] == {'2:1': 'ValueError'}
    restarted.clear_errors()
    assert not WorkStore(path).snapshot()['errors']


def test_errors_not_cleared_by_different_snapshot_or_volume(tmp_path):
    store = WorkStore(tmp_path / 'state.json')
    descriptor = {'type': 'likes', 'id': 'likes', 'account': '42', 'title': 'Мне нравится'}
    volume = {'serial': '1'}
    store.record_result(descriptor, 'M:', volume, ['1:1'], '1:1', 'failed', 'OSError')
    store.record_result(descriptor, 'M:', volume, ['1:1', '2:1'], '1:1', 'success')
    store.record_result(descriptor, 'M:', {'serial': '2'}, ['1:1'], '1:1', 'success')
    assert len(store.snapshot()['errors']) == 1


def test_detailed_error_and_legacy_error_survive_reload(tmp_path):
    path = tmp_path / 'state.json'
    store = WorkStore(path)
    descriptor = {'type': 'album', 'id': '123', 'account': '42', 'title': 'Альбом'}
    volume = {'serial': '1'}
    store.record_result(descriptor, 'M:', volume, ['1:1', '2:1'], '1:1', 'failed', 'NetworkError')
    reason = {'code': 'rate_limit', 'summary': 'Ограничение', 'advice': 'Уменьшите число загрузок',
              'stage': 'загрузка', 'technical': 'HTTP 429', 'title': 'Трек'}
    store.record_result(descriptor, 'M:', volume, ['1:1', '2:1'], '2:1', 'failed', reason)
    tracks = WorkStore(path).snapshot()['errors'][0]['tracks']
    assert tracks['1:1'] == 'NetworkError' and tracks['2:1'] == reason


def test_corrupt_state_is_not_overwritten(tmp_path):
    path = tmp_path / 'state.json'
    path.write_text('{broken', encoding='utf-8')
    with pytest.raises(json.JSONDecodeError):
        WorkStore(path)
    assert path.read_text(encoding='utf-8') == '{broken'


def test_collection_identity_requires_same_account_and_title():
    client = SimpleNamespace(me=SimpleNamespace(account=SimpleNamespace(uid=42)))
    album = Collection('album', 'Старое название', '123')
    descriptor = describe_collection(client, album)
    assert resolve_collection(client, [album], descriptor) == album
    assert resolve_collection(client, [Collection('album', 'Другое название', '123')], descriptor) is None
    client.me.account.uid = 99
    assert resolve_collection(client, [album], descriptor) is None
