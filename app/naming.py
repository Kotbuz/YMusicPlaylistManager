"""Имена треков и безопасное обновление индекса старого формата."""

import json
import os
from pathlib import Path

from app.files import safe_name


def write_json(path, value):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def validate_name(name):
    if not isinstance(name, str) or not name or Path(name).name != name or '/' in name or '\\' in name:
        raise ValueError('Недопустимое имя файла в индексе.')
    return name


def available_name(folder, stem, index, excluded_key=None):
    """Посторонние файлы и имена отсутствующих индексированных файлов заняты."""
    occupied = {path.name.casefold() for path in folder.iterdir()}
    occupied.update(validate_name(name).casefold() for key, name in index['tracks'].items() if key != excluded_key)
    number = 1
    while True:
        suffix = '' if number == 1 else f' ({number})'
        candidate = f'{stem}{suffix}.mp3'
        if candidate.casefold() not in occupied:
            return candidate
        number += 1


def recover_rename(folder, index):
    journal = folder / '.ympm-rename.json'
    if not journal.exists():
        return
    record = json.loads(journal.read_text(encoding='utf-8'))
    old, new, key = validate_name(record['old']), validate_name(record['new']), record['key']
    if index['tracks'].get(key) not in (old, new) or old == new:
        raise ValueError('Не удалось восстановить переименование: журнал не соответствует индексу.')
    old_exists, new_exists = (folder / old).exists(), (folder / new).exists()
    expected = record.get('digest')
    if expected is not None:
        from app.integrity import digest
        present = folder / (old if old_exists and not new_exists else new)
        if present.is_symlink() or not present.is_file() or digest(present) != expected:
            raise ValueError('Файл после прерванного переименования изменён; требуется ручная проверка.')
    if old_exists and not new_exists and index['tracks'][key] == old:
        journal.unlink()
    elif new_exists and not old_exists:
        index['tracks'][key] = new
        if 'prefix' in record:
            index.setdefault('shuffle_prefixes', {})[key] = record['prefix']
        write_json(folder / '.ympm-index.json', index)
        journal.unlink()
    else:
        raise ValueError('Не удалось восстановить переименование: проверьте журнал и файлы вручную.')


def migrate_names(folder, index, report=lambda message: None, may_rename=lambda key, path: True):
    """Убирает только суффиксы, однозначно соответствующие записи индекса."""
    recover_rename(folder, index)
    count = 0
    for key, old in list(index['tracks'].items()):
        validate_name(old)
        try:
            track_id, occurrence = key.rsplit(':', 1)
            if not occurrence.isdigit():
                continue
        except (ValueError, AttributeError):
            continue
        suffix = f' [{safe_name(track_id)}-{occurrence}].mp3'
        if not old.endswith(suffix):
            continue
        source = folder / old
        if not source.is_file() or source.is_symlink():
            continue
        if not may_rename(key, source):
            report(f'Переименование пропущено: {old} — файл изменён или не проверен.')
            continue
        stem = old[:-len(suffix)]
        if not stem:
            continue
        new = available_name(folder, stem, index, key)
        journal = folder / '.ympm-rename.json'
        write_json(journal, {'key': key, 'old': old, 'new': new})
        # Windows не перезаписывает существующий файл при os.rename.
        if os.name != 'nt':
            raise OSError('Переименование поддерживается только в Windows.')
        os.rename(source, folder / new)
        index['tracks'][key] = new
        write_json(folder / '.ympm-index.json', index)
        journal.unlink()
        report(f'Переименовано: {old} → {new}')
        count += 1
    return count
