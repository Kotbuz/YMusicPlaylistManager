"""Параллельная подготовка треков и последовательное сохранение индекса."""

import os
import tempfile
import threading
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

from yandex_music.exceptions import NotFoundError
from yandex_music.utils.request import Request

from app.collections import fetch_collection
from app.control import OperationCancelled, check_cancel
from app.diagnostics import TrackFailure, describe_saved, diagnose
from app.download_requests import DOWNLOAD_REQUESTS, PacedRequest
from app.files import safe_name
from app.integrity import begin_operation, digest, fingerprints, record_track
from app.naming import available_name, migrate_names, write_json
from app.shuffle import name_for_new_file
from app.sync import keys_from_playlist, location, read_index
from app.transfer import stream_download


class TrackUnavailable(Exception):
    pass


@dataclass
class SaveResult:
    summary: str
    failed_keys: set
    attempted_keys: set
    cancelled: bool


def save_playlist(client, playlist, root, report, expected_keys=None, on_track_done=lambda label: None,
                  cancel=None, only_keys=None, on_track_result=lambda key, status, error: None,
                  parallelism=3, on_transfer=lambda event: None, replacements=None, replace_existing=None):
    from mutagen.id3 import ID3, ID3NoHeaderError, TIT2, TPE1, TALB
    from yandex_music import Client, DownloadInfo

    if not isinstance(parallelism, int) or isinstance(parallelism, bool) or not 1 <= parallelism <= 8:
        raise ValueError('Число параллельных загрузок должно быть от 1 до 8.')
    owner, folder = location(client, playlist, root)
    folder.mkdir(parents=True, exist_ok=True)
    index_path = folder / '.ympm-index.json'
    index = read_index(folder)
    check_cancel(cancel)
    renamed = 0 if only_keys is not None else migrate_names(folder, index, report,
                            lambda key, path: key in fingerprints(index) and digest(path) == fingerprints(index)[key])
    check_cancel(cancel)
    full, _ = fetch_collection(client, playlist, owner)
    check_cancel(cancel)
    if full is None or full.tracks is None:
        raise ValueError('Не удалось получить состав плейлиста.')
    if expected_keys is not None and keys_from_playlist(full) != expected_keys:
        raise ValueError('Плейлист изменился после подтверждения; создайте новый план.')

    items = []
    occurrences = {}
    for item in full.tracks:
        track_id = str(item.id)
        occurrences[track_id] = occurrences.get(track_id, 0) + 1
        key = f'{track_id}:{occurrences[track_id]}'
        if only_keys is None or key in only_keys:
            items.append((key, track_id, item))

    local = threading.local()
    replacements = replacements or {}
    indexed_names = Counter(name.casefold() for name in index['tracks'].values())
    source_checksums = fingerprints(index, 'local_replacements')

    def prepare_local(item, track_id, transfer_id, replacement):
        track = getattr(item, 'track', None)
        name = f'Трек {track_id}'
        fd, temp_name = tempfile.mkstemp(prefix='.ympm-', suffix='.tmp', dir=folder)
        try:
            with os.fdopen(fd, 'wb') as output, replacement.path.open('rb') as source:
                report(f'{playlist.title} · Копирование локального MP3: {replacement.filename}')
                while block := source.read(1024 * 1024):
                    check_cancel(cancel)
                    output.write(block)
            if digest(Path(temp_name)) != replacement.checksum:
                raise ValueError('Локальная копия изменилась. Выберите MP3 заново.')
            try:
                tags = ID3(temp_name)
            except ID3NoHeaderError:
                tags = ID3()
            artists = ', '.join(a.name for a in (getattr(track, 'artists', None) or []) if a.name)
            artists = artists or str(tags.get('TPE1', '')) or 'Unknown'
            title = getattr(track, 'title', None) or str(tags.get('TIT2', '')) or Path(replacement.filename).stem
            albums = getattr(track, 'albums', None) or []
            album = getattr(albums[0], 'title', '') if albums else str(tags.get('TALB', ''))
            name = f'{artists} — {title}'
            on_transfer({'id': transfer_id, 'collection': playlist.title, 'title': name, 'phase': 'processing'})
            tags.add(TIT2(encoding=0, text=safe_name(title)))
            tags.add(TPE1(encoding=0, text=safe_name(artists)))
            tags.add(TALB(encoding=0, text=safe_name(album)))
            tags.save(temp_name, v2_version=3)
            with open(temp_name, 'r+b') as stream:
                os.fsync(stream.fileno())
            checksum = digest(Path(temp_name))
            check_cancel(cancel)
            return {'temp': temp_name, 'checksum': checksum, 'source': replacement.checksum,
                    'stem': safe_name(f'{artists} - {title}', limit=150), 'transfer': {}, 'title': name}
        except BaseException as exc:
            Path(temp_name).unlink(missing_ok=True)
            if isinstance(exc, Exception) and not isinstance(exc, OperationCancelled):
                raise TrackFailure('копирование локального MP3', exc, name) from exc
            raise

    def prepare(item, track_id, transfer_id):
        replacement = replacements.get(track_id)
        if replacement is not None:
            return prepare_local(item, track_id, transfer_id, replacement)
        temp_name = None
        stage = 'получение данных трека'
        embedded = getattr(item, 'track', None)
        display = getattr(embedded, 'title', None) or f'Трек {track_id}'
        try:
            check_cancel(cancel)
            if isinstance(client, Client):
                # У каждого потока отдельный клиент и собственные HTTP-заголовки.
                if not hasattr(local, 'client'):
                    original = getattr(client, 'request', None)
                    options = {}
                    if isinstance(original, Request):
                        options['request'] = PacedRequest(cancel, proxy_url=original.proxy_url)
                    local.client = Client(token=client.token, base_url=client.base_url,
                                          language=client.language, **options)
                identifier = getattr(item, 'track_id', None) or track_id
                tracks = local.client.tracks(identifier)
                track = tracks[0] if tracks else None
            else:
                # Локальные тестовые источники не обращаются к сети.
                track = item.fetch_track()
            check_cancel(cancel)
            if track is None:
                raise TrackUnavailable(display)
            artists = ', '.join(a.name for a in (track.artists or []) if a.name) or 'Unknown'
            title = track.title or 'Unknown'
            display = f'{artists} — {title}'
            if getattr(track, 'available', None) is False:
                raise TrackUnavailable(display)
            album = track.albums[0].title if track.albums else ''
            stem = safe_name(f'{artists} - {title}', limit=150)
            report(f'{playlist.title} · Сохранение: {artists} — {title}')
            on_transfer({'id': transfer_id, 'collection': playlist.title,
                         'title': f'{artists} — {title}', 'phase': 'preparing'})
            fd, temp_name = tempfile.mkstemp(prefix='.ympm-', suffix='.tmp', dir=folder)
            os.close(fd)
            stage = 'получение информации для загрузки'
            options = [info for info in track.get_download_info() if info.codec == 'mp3']
            if not options:
                raise ValueError('MP3 недоступен для этого трека.')
            check_cancel(cancel)
            info = max(options, key=lambda info: info.bitrate_in_kbps or 0)
            stage = 'загрузка трека'
            transfer = {}
            if isinstance(info, DownloadInfo):
                def transfer_progress(count, size):
                    transfer.update(bytes=count, total=size)
                    on_transfer({'id': transfer_id, 'phase': 'downloading', 'bytes': count, 'total': size})
                stream_download(info, temp_name, cancel, transfer_progress, request_gate=DOWNLOAD_REQUESTS)
            else:
                # Тестовые источники используют собственную локальную запись.
                info.download(temp_name)
            check_cancel(cancel)
            on_transfer({'id': transfer_id, 'phase': 'processing'})
            stage = 'запись тегов и проверка файла'
            tags = ID3()
            tags.add(TIT2(encoding=0, text=safe_name(title)))
            tags.add(TPE1(encoding=0, text=safe_name(artists)))
            tags.add(TALB(encoding=0, text=safe_name(album)))
            tags.save(temp_name, v2_version=3)
            with open(temp_name, 'r+b') as stream:
                os.fsync(stream.fileno())
            checksum = digest(Path(temp_name))
            check_cancel(cancel)
            return {'temp': temp_name, 'checksum': checksum, 'stem': stem, 'transfer': transfer, 'title': display}
        except BaseException as exc:
            if temp_name is not None and os.path.exists(temp_name):
                os.unlink(temp_name)
            if isinstance(exc, NotFoundError) and stage in (
                    'получение данных трека', 'получение информации для загрузки'):
                raise TrackUnavailable(display) from exc
            if isinstance(exc, TrackUnavailable):
                raise
            if isinstance(exc, Exception) and not isinstance(exc, OperationCancelled):
                raise TrackFailure(stage, exc, display) from exc
            raise

    added = replaced = skipped = failed = unavailable = 0
    errors, failed_keys, attempted_keys = [], set(), set()
    cancelled = False
    halted = False
    write_blocked = False
    next_item = 0
    pending = {}
    preserve_temp = set()

    def record(key, track_id, status, reason=''):
        attempted_keys.add(key)
        on_track_result(key, status, reason)
        on_track_done(f'{playlist.title}: трек {track_id}')

    def cleanup(prepared):
        if prepared and prepared['temp'] not in preserve_temp:
            path = Path(prepared['temp'])
            if path.exists():
                path.unlink()

    executor = ThreadPoolExecutor(max_workers=parallelism, thread_name_prefix='ympm-track')
    try:
        while next_item < len(items) or pending:
            if cancel is not None and cancel.is_set():
                cancelled = True
            while not cancelled and not halted and len(pending) < parallelism and next_item < len(items):
                key, track_id, item = items[next_item]
                next_item += 1
                try:
                    previous = index['tracks'].get(key)
                    previous_digest = None
                    if previous:
                        path = folder / previous
                        if path.parent != folder or path.name != previous:
                            raise ValueError('Недопустимый путь в индексе.')
                        if path.is_file():
                            original = fingerprints(index).get(key)
                            if (path.is_symlink() or indexed_names[previous.casefold()] != 1
                                    or original is None or digest(path) != original):
                                report(f'Оставлен без изменений: {previous} — файл изменён или не проверен.')
                                status = 'unchanged'
                            else:
                                status = 'success'
                            replacement = replacements.get(track_id)
                            if (status == 'success' and replacement is not None
                                    and source_checksums.get(key) != replacement.checksum
                                    and (replace_existing is None or key in replace_existing)):
                                previous_digest = original
                            else:
                                skipped += 1
                                record(key, track_id, status)
                                continue
                    transfer_id = uuid.uuid4().hex
                    on_transfer({'id': transfer_id, 'collection': playlist.title,
                                 'title': f'Трек {track_id}', 'phase': 'preparing'})
                    future = executor.submit(prepare, item, track_id, transfer_id)
                    pending[future] = (key, track_id, previous, previous_digest, transfer_id)
                except Exception as exc:
                    failed += 1
                    failed_keys.add(key)
                    reason = diagnose(exc, 'проверка файла')
                    errors.append(f'{track_id}: {describe_saved(reason)}')
                    record(key, track_id, 'failed', reason)
            if not pending:
                break
            done, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for future in done:
                key, track_id, previous, previous_digest, transfer_id = pending.pop(future)
                prepared = None
                try:
                    prepared = future.result()
                    if write_blocked or (cancel is not None and cancel.is_set()):
                        cancelled = cancelled or bool(cancel is not None and cancel.is_set())
                        on_transfer({'id': transfer_id, 'phase': 'cancelled'})
                        continue
                    prefix = None
                    if previous:
                        name = previous
                    elif index.get('shuffle') is True:
                        name, prefix = name_for_new_file(folder, prepared['stem'], index)
                    else:
                        name = available_name(folder, prepared['stem'], index, key)
                    path = folder / name
                    if previous_digest is not None:
                        if path.is_symlink() or not path.is_file() or digest(path) != previous_digest:
                            raise FileExistsError('Файл в папке изменился после проверки; замена отменена.')
                    elif path.exists() or path.is_symlink():
                        raise FileExistsError('Файл с таким именем уже существует; он не изменён.')
                    check_cancel(cancel)
                    record_data = {'kind': 'replace' if previous_digest is not None else 'add',
                                   'key': key, 'name': name, 'temp': Path(prepared['temp']).name,
                                   'digest': prepared['checksum'], 'prefix': prefix,
                                   'previous_digest': previous_digest, 'source': prepared.get('source')}
                    begin_operation(folder, record_data)
                    preserve_temp.add(prepared['temp'])
                    if os.name != 'nt':
                        raise OSError('Запись поддерживается только в Windows.')
                    if previous_digest is not None:
                        os.replace(prepared['temp'], path)
                        replaced += 1
                    else:
                        os.rename(prepared['temp'], path)
                        added += 1
                    record_track(index, record_data)
                    write_json(index_path, index)
                    (folder / '.ympm-operation.json').unlink()
                    preserve_temp.discard(prepared['temp'])
                    on_transfer({'id': transfer_id, 'phase': 'done', **prepared['transfer']})
                    record(key, track_id, 'success')
                except OperationCancelled:
                    cancelled = True
                    on_transfer({'id': transfer_id, 'phase': 'cancelled'})
                except TrackUnavailable as exc:
                    unavailable += 1
                    message = f'{exc} — трек недоступен в Яндекс Музыке.'
                    errors.append(message)
                    report(f'{playlist.title} · {message}')
                    on_transfer({'id': transfer_id, 'phase': 'unavailable', 'title': str(exc),
                                 'collection': playlist.title})
                    record(key, track_id, 'unavailable')
                except Exception as exc:
                    failed += 1
                    failed_keys.add(key)
                    reason = diagnose(exc, 'сохранение файла', prepared['title'] if prepared else '')
                    on_transfer({'id': transfer_id, 'phase': 'error', 'summary': reason['summary'],
                                 'advice': reason['advice']})
                    errors.append(f'{track_id}: {describe_saved(reason)}')
                    if reason['code'] == 'rate_limit':
                        halted = True
                        errors.append('Новые загрузки остановлены из-за ограничения сервиса; остальные треки можно продолжить после изменения настроек.')
                    if (folder / '.ympm-operation.json').exists():
                        errors.append('Дальнейшая запись остановлена; при следующем запуске будет проверен журнал операции.')
                        halted = True
                        write_blocked = True
                    record(key, track_id, 'failed', reason)
                finally:
                    cleanup(prepared)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
        for future in pending:
            if not future.cancelled():
                try:
                    cleanup(future.result())
                except Exception:
                    pass

    cancelled = cancelled or bool(cancel is not None and cancel.is_set())
    summary = (f'Готово. Переименовано: {renamed}, добавлено: {added}, пропущено: {skipped}, '
               f'недоступно: {unavailable}, ошибок: {failed}.\nПапка: {folder}')
    if replaced:
        summary += f'\nЗаменено локальными MP3: {replaced}.'
    if errors:
        summary += '\n\n' + '\n'.join(errors)
    if cancelled:
        summary += '\nЗагрузка отменена; необработанные треки можно сохранить при следующей синхронизации.'
    return SaveResult(summary, failed_keys, attempted_keys, cancelled)
