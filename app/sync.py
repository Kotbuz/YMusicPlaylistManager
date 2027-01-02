"""Планирование и подтверждённое удаление управляемых файлов."""

import json
from collections import Counter
from pathlib import Path

from app.files import safe_name
from app.naming import recover_rename, validate_name, write_json
from app.integrity import begin_operation, digest, fingerprints, recover_operation
from app.collections import Collection, collection_location, fetch_collection
from app.control import check_cancel


def location(client, playlist, root):
    if isinstance(playlist, Collection):
        return collection_location(client, playlist, root)
    owner = getattr(getattr(playlist, 'owner', None), 'uid', None) or client.me.account.uid
    name = safe_name(playlist.title) + ' [' + safe_name(str(owner)) + '-' + safe_name(str(playlist.kind)) + ']'
    return owner, Path(root) / name


def read_index(folder):
    path = folder / '.ympm-index.json'
    if not path.exists():
        return {'version': 1, 'tracks': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('tracks'), dict):
        raise ValueError('Индекс повреждён или имеет неподдерживаемый формат.')
    for key, name in data['tracks'].items():
        if not isinstance(key, str):
            raise ValueError('Недопустимый идентификатор в индексе.')
        validate_name(name)
    fingerprints(data)
    fingerprints(data, 'local_replacements')
    return data


def snapshot(client, playlist, owner):
    full, _ = fetch_collection(client, playlist, owner)
    return keys_from_playlist(full)


def keys_from_playlist(full):
    if full is None or full.tracks is None:
        raise ValueError('Не удалось получить состав плейлиста.')
    tracks = list(full.tracks)
    count = getattr(full, 'track_count', None)
    if not isinstance(count, int) or count < 0 or count != len(tracks):
        raise ValueError('Не удалось подтвердить полноту плейлиста; синхронизация отменена.')
    keys, counts = [], Counter()
    for item in tracks:
        if getattr(item, 'id', None) is None:
            raise ValueError('У трека отсутствует идентификатор; синхронизация отменена.')
        track_id = str(item.id)
        counts[track_id] += 1
        keys.append(f'{track_id}:{counts[track_id]}')
    return keys


def build_plan(client, playlist, root, report=lambda message: None, replacements=None):
    owner, folder = location(client, playlist, root)
    if folder.is_symlink():
        raise ValueError('Папка плейлиста является ссылкой; синхронизация остановлена.')
    index = read_index(folder)
    if folder.is_dir():
        if (folder / '.ympm-rename.json').exists():
            recover_rename(folder, index)
            report('Восстановлен индекс после переименования.')
        message = recover_operation(folder, index)
        if message:
            report(message)
    full, allow_deletions = fetch_collection(client, playlist, owner)
    keys = keys_from_playlist(full)
    current = set(keys)
    indexed = index['tracks']
    names = Counter(name.casefold() for name in indexed.values())
    old_counts = Counter(key.rsplit(':', 1)[0] for key in indexed if ':' in key)
    new_counts = Counter(key.rsplit(':', 1)[0] for key in keys)
    deletes, review_deletes, conflicts, legacy = [], [], [], []
    checksums = fingerprints(index)
    current_files = {}
    for key, name in indexed.items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or names[name.casefold()] != 1:
            continue
        value = digest(path)
        current_files[key] = value
        if key not in checksums:
            legacy.append({'key': key, 'name': name, 'digest': value})
    for key, name in indexed.items():
        if key in current:
            continue
        path = folder / name
        track_id = key.rsplit(':', 1)[0]
        if old_counts[track_id] > 1 or new_counts[track_id] > 1:
            conflicts.append(f'{name}: повторяющийся трек требует ручной проверки')
        elif names[name.casefold()] != 1:
            conflicts.append(f'{name}: несколько записей указывают на один файл')
        elif path.is_symlink() or not path.is_file():
            conflicts.append(f'{name}: файл отсутствует или является ссылкой')
        elif key not in checksums:
            conflicts.append(f'{name}: нет исходной контрольной суммы; удаление запрещено')
        elif current_files[key] != checksums[key]:
            conflicts.append(f'{name}: файл изменён вручную; удаление запрещено')
        elif allow_deletions:
            deletes.append({'key': key, 'name': name, 'digest': current_files[key]})
        else:
            review_deletes.append({'key': key, 'name': name, 'digest': current_files[key]})
            conflicts.append(f'{name}: полнота списка не подтверждена; требуется отдельная проверка')
    for key in current:
        if key in indexed and key in checksums and key in current_files and current_files[key] != checksums[key]:
            conflicts.append(f'{indexed[key]}: файл изменён вручную; оставлен без изменений')
    existing = sum(1 for key in keys if key in current_files)
    replacements = replacements or {}
    local_sources = fingerprints(index, 'local_replacements')
    replace = {key: indexed[key] for key in keys
               if key in current_files and current_files[key] == checksums.get(key)
               and (source := replacements.get(key.rsplit(':', 1)[0])) is not None
               and local_sources.get(key) != source.checksum}
    return {'playlist': playlist, 'owner': owner, 'folder': folder, 'keys': keys,
            'index': index, 'add': len(keys) - existing, 'existing': existing - len(replace),
            'replace': replace, 'replacements': replacements,
            'deletes': deletes, 'review_deletes': review_deletes, 'conflicts': conflicts, 'legacy': legacy,
            'allow_deletions': allow_deletions}


def establish_baselines(plan):
    """Принимает текущие версии старых файлов, не утверждая их исходность."""
    folder = plan['folder']
    index = read_index(folder)
    if index != plan['index']:
        raise ValueError('Индекс изменился после подтверждения; создайте новый план.')
    for item in plan['legacy']:
        path = folder / item['name']
        if path.is_symlink() or not path.is_file() or digest(path) != item['digest']:
            raise ValueError(f'Файл изменился после подготовки плана: {item["name"]}.')
    for item in plan['legacy']:
        index.setdefault('fingerprints', {})[item['key']] = item['digest']
    if plan['legacy']:
        write_json(folder / '.ympm-index.json', index)
    plan['index'] = index
    return len(plan['legacy'])


def apply_deletions(client, plan, report=lambda message: None, cancel=None):
    check_cancel(cancel)
    folder = plan['folder']
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Папка назначения изменилась или недоступна.')
    if snapshot(client, plan['playlist'], plan['owner']) != plan['keys']:
        raise ValueError('Плейлист изменился после подтверждения; создайте новый план.')
    index = read_index(folder)
    if index != plan['index']:
        raise ValueError('Индекс изменился после подтверждения; создайте новый план.')
    for entry in plan['deletes']:
        check_cancel(cancel)
        path = folder / entry['name']
        if path.is_symlink() or not path.is_file() or digest(path) != entry['digest']:
            raise ValueError(f'Файл изменился после подтверждения: {entry["name"]}. Создайте новый план.')
    deleted = []
    for entry in plan['deletes']:
        check_cancel(cancel)
        path = folder / entry['name']
        if path.is_symlink() or not path.is_file() or digest(path) != entry['digest']:
            raise ValueError(f'Файл изменился перед удалением: {entry["name"]}.')
        begin_operation(folder, {'kind': 'delete', 'key': entry['key'], 'name': entry['name'], 'digest': entry['digest']})
        path.unlink()
        del index['tracks'][entry['key']]
        index.get('fingerprints', {}).pop(entry['key'], None)
        index.get('shuffle_prefixes', {}).pop(entry['key'], None)
        index.get('local_replacements', {}).pop(entry['key'], None)
        write_json(folder / '.ympm-index.json', index)
        (folder / '.ympm-operation.json').unlink()
        deleted.append(entry['name'])
        report(f'Удалено: {entry["name"]}')
    return deleted
