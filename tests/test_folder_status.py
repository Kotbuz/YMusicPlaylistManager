from types import SimpleNamespace as Obj

from app.folder_status import inspect_destination
from app.naming import write_json


def test_local_statuses_and_unmatched_folders(tmp_path):
    client = Obj(me=Obj(account=Obj(uid=42)))
    playlists = [Obj(title='First', owner=Obj(uid=42), kind=1),
                 Obj(title='Second', owner=Obj(uid=42), kind=2),
                 Obj(title='Third', owner=Obj(uid=42), kind=3)]
    saved = tmp_path / 'First [42-1]'
    saved.mkdir()
    write_json(saved / '.ympm-index.json', {'version': 1, 'tracks': {}})
    bad = tmp_path / 'Third [42-3]'
    bad.mkdir()
    (bad / '.ympm-index.json').write_text('{', encoding='utf-8')
    local = tmp_path / 'Other [42-5]'
    local.mkdir()
    write_json(local / '.ympm-index.json', {'version': 1, 'tracks': {}})
    foreign = tmp_path / 'Photos'
    foreign.mkdir()
    statuses, folders, note = inspect_destination(client, playlists, str(tmp_path))
    assert statuses == ['Есть в папке', 'Ещё не сохранён', 'Не удалось проверить']
    assert folders == ['Other [42-5]']
    assert not note


def test_missing_destination_is_not_reported_as_missing_playlist(tmp_path):
    playlist = Obj(title='First', owner=Obj(uid=42), kind=1)
    statuses, folders, note = inspect_destination(None, [playlist], str(tmp_path / 'missing'))
    assert statuses == ['Не удалось проверить'] and not folders and note
