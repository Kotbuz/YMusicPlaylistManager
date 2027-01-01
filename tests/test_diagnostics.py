import errno
from types import SimpleNamespace

from app.diagnostics import TrackFailure, describe_saved, diagnose


def test_rate_limit_from_existing_yandex_error_is_explained():
    error = type('NetworkError', (Exception,), {})("Unknown HTTPError (429): b'Concurrency limit exceeded'")
    result = diagnose(TrackFailure('получение данных трека', error, 'Исполнитель — Трек'))
    assert result['code'] == 'rate_limit'
    assert '1–2' in result['advice']
    assert 'HTTP 429' in result['technical']


def test_http_error_is_classified_through_sanitized_cause():
    inner = Exception('https://secret.example/?access_token=secret')
    inner.response = SimpleNamespace(status_code=429)
    outer = OSError('Сетевая ошибка')
    outer.__cause__ = inner
    result = diagnose(outer, 'загрузка трека')
    assert result['code'] == 'rate_limit'
    assert 'secret' not in str(result)


def test_access_and_disk_errors_offer_distinct_suggestions():
    denied = type('UnauthorizedError', (Exception,), {})(None)
    assert diagnose(denied)['code'] == 'access'
    assert diagnose(OSError(errno.ENOSPC, 'диск заполнен'))['code'] == 'space'
    assert diagnose(PermissionError('закрытый файл'))['code'] == 'permission'


def test_legacy_errors_do_not_claim_an_unobserved_cause():
    text = describe_saved('OSError')
    assert 'подробности старой ошибки не сохранились' in text
