"""Проверка состава и содержимого локальных коллекций без изменения файлов."""

import hashlib
import stat
from collections import Counter

from app.collections import fetch_collection
from app.control import check_cancel
from app.integrity import fingerprints
from app.sync import keys_from_playlist, location, read_index


def _checksum(path, cancel):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            check_cancel(cancel)
            block = stream.read(1024 * 1024)
            if not block:
                break
            value.update(block)
    return value.hexdigest()


def _track_names(tracks, keys):
    result = {}
    for item, key in zip(tracks, keys):
        track = getattr(item, 'track', None)
        title = getattr(track, 'title', None) if track is not None else None
        artists = getattr(track, 'artists', None) or [] if track is not None else []
        names = ', '.join(getattr(artist, 'name', '') for artist in artists if getattr(artist, 'name', ''))
        result[key] = (f'{names} — {title}' if names and title else title) or f'Трек ID {key}'
    return result


def verify_collection(client, collection, root, cancel=None):
    """Сравнивает данные; журналы восстановления и файлы не изменяются."""
    check_cancel(cancel)
    owner, folder = location(client, collection, root)
    if folder.is_symlink():
        raise ValueError('Папка коллекции является ссылкой; проверка остановлена.')
    full, complete = fetch_collection(client, collection, owner)
    check_cancel(cancel)
    keys = keys_from_playlist(full)
    labels = _track_names(full.tracks, keys)
    return _verify_files(collection.title, folder, keys, labels, complete, cancel)


def verify_local_folder(folder, cancel=None):
    """Проверяет все записи индекса папки без обращения к сервису."""
    return _verify_files(folder.name, folder, None, {}, False, cancel)


def _verify_files(title, folder, keys, labels, complete, cancel):
    check_cancel(cancel)
    if folder.is_symlink() or folder.is_junction():
        raise ValueError('Папка коллекции является ссылкой; проверка остановлена.')
    local_only = keys is None
    result = {'title': title, 'folder': folder, 'total': len(keys or ()),
              'verified': 0, 'missing': [], 'changed': [], 'unverified': [],
              'unmatched': [], 'extra': [], 'warnings': [], 'complete': complete}
    if local_only:
        result['warnings'].append('Проверены записи локального индекса. Состав с Яндекс Музыкой не сверялся.')
    elif not complete:
        result['warnings'].append('Полнота списка сервиса не подтверждена; результаты относятся только к полученным трекам.')
    try:
        folder_stat = folder.stat()
    except FileNotFoundError:
        result['missing'] = [labels[key] for key in keys or ()]
        result['warnings'].append('Папка коллекции ещё не создана.')
        return result
    if not stat.S_ISDIR(folder_stat.st_mode):
        raise ValueError('Путь коллекции не является папкой.')
    try:
        index_stat = (folder / '.ympm-index.json').lstat()
    except FileNotFoundError:
        result['warnings'].append('Индекс приложения отсутствует; нельзя надёжно сопоставить файлы и треки.')
        result['unverified'] = [labels[key] for key in keys or ()]
        return result
    if not stat.S_ISREG(index_stat.st_mode):
        raise ValueError('Индекс не является обычным файлом.')
    index = read_index(folder)
    if (folder / '.ympm-operation.json').exists() or (folder / '.ympm-rename.json').exists():
        result['warnings'].append('Обнаружена незавершённая операция; сначала требуется восстановление при синхронизации.')
    indexed = index['tracks']
    if local_only:
        keys = list(indexed)
        labels = indexed
        result['total'] = len(keys)
    sums = fingerprints(index)
    repeated = Counter(name.casefold() for name in indexed.values())
    for key in keys:
        check_cancel(cancel)
        label = labels[key]
        name = indexed.get(key)
        if name is None:
            result['unmatched'].append(label + ' — нет записи в индексе, наличие файла не подтверждено')
            continue
        path = folder / name
        if repeated[name.casefold()] != 1:
            result['unverified'].append(f'{label} — неоднозначная запись: {name}')
            continue
        try:
            info = path.lstat()
        except FileNotFoundError:
            result['missing'].append(f'{label} — файл отсутствует: {name}')
            continue
        except OSError as exc:
            result['unverified'].append(f'{label} — файл не удалось проверить: {type(exc).__name__}')
            continue
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            result['unverified'].append(f'{label} — файл является ссылкой или не является обычным файлом: {name}')
        elif key not in sums:
            result['unverified'].append(f'{label} — нет исходной контрольной суммы: {name}')
        else:
            try:
                if _checksum(path, cancel) == sums[key]:
                    result['verified'] += 1
                else:
                    result['changed'].append(f'{label} — содержимое изменилось: {name}')
            except OSError as exc:
                result['unverified'].append(f'{label} — файл не удалось прочитать: {type(exc).__name__}')
    current = set(keys)
    for key, name in indexed.items():
        if key not in current:
            check_cancel(cancel)
            try:
                info = (folder / name).lstat()
            except FileNotFoundError:
                result['unverified'].append(f'Запись вне полученного списка: файл отсутствует: {name}')
                continue
            except OSError as exc:
                result['unverified'].append(f'Запись вне полученного списка не проверена: {name} ({type(exc).__name__})')
                continue
            if stat.S_ISREG(info.st_mode):
                result['extra'].append(name)
            else:
                result['unverified'].append(f'Запись вне полученного списка не является обычным файлом: {name}')
    return result


def format_verification(result):
    lines = [result['title'], f'Папка: {result["folder"]}',
             f'Получено треков: {result["total"]}; сумма совпала: {result["verified"]}; '
             f'отсутствуют: {len(result["missing"])}; изменены: {len(result["changed"])}; '
             f'не сопоставлены: {len(result["unmatched"])}; не удалось проверить: {len(result["unverified"])}.']
    lines.extend('ВНИМАНИЕ: ' + item for item in result['warnings'])
    for key, title in [('missing', 'ОТСУТСТВУЕТ'), ('changed', 'ИЗМЕНЁН'),
                       ('unmatched', 'НЕ СОПОСТАВЛЕН'), ('unverified', 'НЕ ПРОВЕРЕН')]:
        lines.extend(f'{title}: {item}' for item in result[key])
    extra_label = 'ЕСТЬ В ПАПКЕ, НО НЕТ В ПОЛУЧЕННОМ СПИСКЕ'
    lines.extend(f'{extra_label}: {name}' for name in result['extra'])
    if not any(result[key] for key in ('missing', 'changed', 'unmatched', 'unverified', 'extra', 'warnings')):
        lines.append('Состав по индексу совпадает, контрольные суммы всех файлов совпадают с индексом.')
    return '\n'.join(lines)
