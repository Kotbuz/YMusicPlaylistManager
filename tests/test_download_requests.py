import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.control import OperationCancelled
from app.download_requests import DownloadRequests


def test_starts_are_spaced_and_retry_after_delays_next_request():
    gate = DownloadRequests()
    now = 10.0
    waits = []

    def sleep(delay):
        nonlocal now
        waits.append(delay)
        now += delay

    with patch('app.download_requests.time.monotonic', side_effect=lambda: now), \
         patch('app.download_requests.time.sleep', side_effect=sleep):
        gate.wait(None)
        gate.wait(None)
        assert waits == [0.5]
        gate.observe(SimpleNamespace(status_code=429, headers={'Retry-After': '3'}))
        gate.wait(None)
        assert now == 13.5


def test_cancel_interrupts_wait_for_next_slot():
    gate = DownloadRequests()
    gate.wait(None)
    cancel = threading.Event()
    with patch.object(cancel, 'wait', side_effect=lambda _: cancel.set()):
        with pytest.raises(OperationCancelled):
            gate.wait(cancel)
