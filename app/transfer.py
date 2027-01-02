"""Потоковая запись ответа с сообщением прогресса и возможностью отмены."""

import time

import requests
from yandex_music.utils.request import USER_AGENT

from app.control import check_cancel


def stream_download(info, path, cancel, on_progress, request_get=None, request_gate=None):
    get = request_get or requests.get
    check_cancel(cancel)
    link = info.direct_link or info.get_direct_link()
    check_cancel(cancel)
    proxies = getattr(info.client.request, 'proxies', None)
    options = {}
    if request_gate is not None:
        request_gate.wait(cancel)
        options['hooks'] = {'response': request_gate.observe}
    try:
        with get(link, stream=True, timeout=(10, 30), proxies=proxies,
                 headers={'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'}, **options) as response:
            response.raise_for_status()
            size = None
            if response.headers.get('Content-Encoding', 'identity').lower() in ('', 'identity'):
                try:
                    value = int(response.headers.get('Content-Length', ''))
                    if value > 0:
                        size = value
                except (TypeError, ValueError):
                    pass
            count, last_report = 0, time.monotonic()
            on_progress(count, size)
            with open(path, 'wb') as output:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    check_cancel(cancel)
                    if not chunk:
                        continue
                    output.write(chunk)
                    count += len(chunk)
                    now = time.monotonic()
                    if now - last_report >= 0.15:
                        on_progress(count, size)
                        last_report = now
            check_cancel(cancel)
            on_progress(count, size)
            if count == 0 or (size is not None and count != size):
                raise OSError('Аудиофайл загружен не полностью.')
    except requests.RequestException as exc:
        # URL может содержать временный ключ доступа и не должен попадать в отчёт.
        raise OSError('Сетевая ошибка при загрузке трека.') from exc
