"""Контроль содержимого и восстановление незавершённых файловых операций."""

import hashlib
import json
import os

from app.naming import validate_name, write_json


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def fingerprints(index):
    value = index.get('fingerprints', {})
    if not isinstance(value, dict):
        raise ValueError('Некорректные контрольные суммы в индексе.')
    for key, value in value.items():
        if key not in index['tracks'] or not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
            raise ValueError('Некорректная контрольная сумма в индексе.')
    return index.get('fingerprints', {})


def begin_operation(folder, record):
    journal = folder / '.ympm-operation.json'
    if journal.exists():
        raise ValueError('Сначала необходимо восстановить предыдущую операцию.')
    write_json(journal, record)


def recover_operation(folder, index):
    """Восстанавливает индекс; неоднозначные файлы оставляет нетронутыми."""
    journal = folder / '.ympm-operation.json'
    if not journal.exists():
        return None
    record = json.loads(journal.read_text(encoding='utf-8'))
    name = validate_name(record['name'])
    key, kind = record['key'], record['kind']
    expected = record['digest']
    if not isinstance(key, str) or not isinstance(expected, str) or len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
        raise ValueError('Некорректный журнал операции.')
    path = folder / name
    if path.is_symlink():
        raise ValueError('Файл в журнале является ссылкой; требуется ручная проверка.')
    if kind == 'delete':
        if index['tracks'].get(key) not in (name, None):
            raise ValueError('Индекс не соответствует журналу удаления.')
        if path.exists():
            if not path.is_file() or digest(path) != expected or index['tracks'].get(key) != name:
                raise ValueError('Файл после прерванного удаления изменён; требуется ручная проверка.')
            journal.unlink()
            return 'Прерванное удаление отменено; потребуется новое подтверждение.'
        index['tracks'].pop(key, None)
        index.get('fingerprints', {}).pop(key, None)
        index.get('shuffle_prefixes', {}).pop(key, None)
        write_json(folder / '.ympm-index.json', index)
        journal.unlink()
        return f'Индекс обновлён после удаления: {name}'
    if kind == 'add':
        temp = validate_name(record['temp'])
        if not temp.startswith('.ympm-') or not temp.endswith('.tmp') or temp == name:
            raise ValueError('Некорректный временный файл в журнале.')
        staged = folder / temp
        if index['tracks'].get(key) not in (None, name) or staged.is_symlink():
            raise ValueError('Индекс не соответствует журналу записи.')
        if path.exists():
            if not path.is_file() or digest(path) != expected or staged.exists():
                raise ValueError('Неоднозначный результат записи; требуется ручная проверка.')
        elif staged.is_file() and digest(staged) == expected:
            os.rename(staged, path)
        else:
            raise ValueError('Временный файл записи отсутствует или изменён; требуется ручная проверка.')
        index['tracks'][key] = name
        index.setdefault('fingerprints', {})[key] = expected
        if record.get('prefix') is not None:
            index.setdefault('shuffle_prefixes', {})[key] = record['prefix']
        write_json(folder / '.ympm-index.json', index)
        journal.unlink()
        return f'Восстановлена запись: {name}'
    raise ValueError('Неизвестный тип операции в журнале.')
