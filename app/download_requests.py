"""Общий интервал между запусками сетевых запросов загрузки."""

import threading
import time
from email.utils import parsedate_to_datetime

from yandex_music.utils.request import Request

from app.control import check_cancel


class DownloadRequests:
    def __init__(self, interval=0.5):
        self.interval = interval
        self.lock = threading.Lock()
        self.next_start = 0.0

    def wait(self, cancel):
        while True:
            check_cancel(cancel)
            with self.lock:
                now = time.monotonic()
                delay = self.next_start - now
                if delay <= 0:
                    check_cancel(cancel)
                    self.next_start = now + self.interval
                    return
            if cancel is None:
                time.sleep(min(delay, 1))
            else:
                cancel.wait(min(delay, 1))

    def observe(self, response, **_):
        if response.status_code != 429:
            return
        retry_after = response.headers.get('Retry-After', '')
        try:
            seconds = int(retry_after)
        except ValueError:
            try:
                seconds = parsedate_to_datetime(retry_after).timestamp() - time.time()
            except (ValueError, OverflowError, OSError):
                seconds = 2
        with self.lock:
            self.next_start = max(self.next_start, time.monotonic() + max(self.interval, seconds))


DOWNLOAD_REQUESTS = DownloadRequests()


class PacedRequest(Request):
    """Использует обработку ответов библиотеки и общий интервал приложения."""

    def __init__(self, cancel, **kwargs):
        super().__init__(**kwargs)
        self.cancel = cancel

    def _request_wrapper(self, *args, **kwargs):
        DOWNLOAD_REQUESTS.wait(self.cancel)
        kwargs['hooks'] = {'response': DOWNLOAD_REQUESTS.observe}
        return super()._request_wrapper(*args, **kwargs)
