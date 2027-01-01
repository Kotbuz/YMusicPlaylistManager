"""Планирование и безопасное случайное переименование управляемых файлов."""

import copy
import os
import re
import secrets
from collections import Counter

from app.integrity import digest, fingerprints, recover_operation
from app.naming import recover_rename, validate_name, write_json
from app.sync import read_index


def prefixes(index):
    values = index.get('shuffle_prefixes', {})
    if not isinstance(values, dict):
        raise ValueError('Повреждены сведения о перемешивании.')
    for key, prefix in values.items():
        if key not in index['tracks'] or not isinstance(prefix, str) or not re.fullmatch(r'\d{6,}', prefix):
            raise ValueError('Повреждены сведения о префиксах.')
        if not index['tracks'][key].startswith(prefix + ' - '):
            raise ValueError('Имя файла не соответствует сохранённому префиксу.')
    return values


def random_prefix(used):
    width = max(6, len(str(max(1, len(used) * 4))))
    while True:
        number = f'{secrets.randbelow(10 ** width):0{width}d}'
        if number not in used:
            used.add(number)
            return number


def used_prefixes(folder, index):
    used = set(prefixes(index).values())
    if folder.is_dir():
        for path in folder.iterdir():
            match = re.match(r'^(\d{6,}) - ', path.name)
            if match:
                used.add(match.group(1))
    return used


def name_for_new_file(folder, stem, index):
    prefix = random_prefix(used_prefixes(folder, index))
    return f'{prefix} - {stem}.mp3', prefix


def build_shuffle_plan(folder, report=lambda message: None):
    if folder.is_symlink() or not folder.is_dir() or not (folder / '.ympm-index.json').is_file():
        raise ValueError('Папка плейлиста или индекс недоступны.')
    index = read_index(folder)
    if (folder / '.ympm-rename.json').exists():
        recover_rename(folder, index)
        report('Восстановлен индекс после переименования.')
    message = recover_operation(folder, index)
    if message:
        report(message)
    old_prefixes = prefixes(index)
    checksum_map = fingerprints(index)
    duplicates = Counter(name.casefold() for name in index['tracks'].values())
    occupied = {path.name.casefold() for path in folder.iterdir()}
    occupied.update(name.casefold() for name in index['tracks'].values())
    used = used_prefixes(folder, index)
    entries, skipped = [], []
    for key, name in index['tracks'].items():
        validate_name(name)
        path = folder / name
        if duplicates[name.casefold()] != 1 or path.is_symlink() or not path.is_file():
            skipped.append(f'{name}: файл отсутствует, является ссылкой или имеет неоднозначную запись')
            continue
        checksum = checksum_map.get(key)
        if checksum is None or digest(path) != checksum:
            skipped.append(f'{name}: файл изменён или его исходное состояние не подтверждено')
            continue
        stem = name.removesuffix('.mp3') if name.endswith('.mp3') else name
        if key in old_prefixes:
            stem = stem[len(old_prefixes[key]) + 3:]
        while True:
            prefix = random_prefix(used)
            new = f'{prefix} - {stem}.mp3'
            if new.casefold() not in occupied:
                occupied.add(new.casefold())
                break
        entries.append({'key': key, 'old': name, 'new': new, 'prefix': prefix, 'digest': checksum})
    return {'folder': folder, 'index': copy.deepcopy(index), 'entries': entries, 'skipped': skipped}


def apply_shuffle(plan, report=lambda message: None):
    folder = plan['folder']
    if folder.is_symlink() or not folder.is_dir() or read_index(folder) != plan['index']:
        raise ValueError('Папка или индекс изменились; создайте новый план.')
    if (folder / '.ympm-rename.json').exists() or (folder / '.ympm-operation.json').exists():
        raise ValueError('Обнаружена незавершённая операция; создайте новый план.')
    for item in plan['entries']:
        old, new = folder / item['old'], folder / item['new']
        if old.is_symlink() or not old.is_file() or digest(old) != item['digest'] or new.exists():
            raise ValueError(f'Файлы изменились после подготовки плана: {item["old"]}.')
    if not plan['entries']:
        return 0
    index = copy.deepcopy(plan['index'])
    index['shuffle'] = True
    write_json(folder / '.ympm-index.json', index)
    for item in plan['entries']:
        old, new = folder / item['old'], folder / item['new']
        if old.is_symlink() or not old.is_file() or digest(old) != item['digest'] or new.exists():
            raise ValueError(f'Файл изменился перед переименованием: {item["old"]}.')
        if os.name != 'nt':
            raise OSError('Переименование поддерживается только в Windows.')
        write_json(folder / '.ympm-rename.json', item)
        os.rename(old, new)
        index['tracks'][item['key']] = item['new']
        index.setdefault('shuffle_prefixes', {})[item['key']] = item['prefix']
        write_json(folder / '.ympm-index.json', index)
        (folder / '.ympm-rename.json').unlink()
        report(f'Переименовано: {item["old"]} → {item["new"]}')
    return len(plan['entries'])
