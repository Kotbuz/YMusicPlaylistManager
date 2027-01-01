import threading

import pytest
import requests

from app.auth import AuthError, VERIFY_URL, authenticate


class Response:
    def __init__(self, value):
        self.value = value

    def raise_for_status(self):
        pass

    def json(self):
        return self.value


class Session:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.closed = False
        self.calls = []

    def post(self, url, data, timeout):
        self.calls.append((url, timeout))
        result = next(self.replies)
        if isinstance(result, Exception):
            raise result
        return Response(result)

    def close(self):
        self.closed = True


class Event:
    def __init__(self, cancelled=False):
        self.cancelled = cancelled

    def wait(self, timeout):
        return self.cancelled

    def is_set(self):
        return self.cancelled


def test_device_auth_success_and_pending():
    session = Session([{'user_code': 'ABC123', 'device_code': 'device', 'interval': 1, 'expires_in': 20},
                       {'error': 'authorization_pending'}, {'access_token': 'token'}])
    codes = []
    token = authenticate(lambda code, url: codes.append((code, url)), Event(), session)
    assert token == 'token' and codes == [('ABC123', VERIFY_URL)]
    assert session.closed and len(session.calls) == 3


def test_cancel_before_token_poll():
    session = Session([{'user_code': 'ABC', 'device_code': 'device', 'interval': 1}])
    with pytest.raises(AuthError, match='отменён'):
        authenticate(lambda code, url: None, Event(True), session)
    assert len(session.calls) == 1 and session.closed


def test_connection_error_does_not_expose_sensitive_details():
    session = Session([requests.ConnectionError('sensitive value')])
    with pytest.raises(AuthError) as error:
        authenticate(lambda code, url: None, threading.Event(), session)
    assert 'sensitive value' not in str(error.value)
    assert session.closed


def test_denied_authorization_is_reported_without_response_contents():
    session = Session([{'user_code': 'ABC', 'device_code': 'device', 'interval': 1},
                       {'error': 'access_denied', 'error_description': 'private'}])
    with pytest.raises(AuthError) as error:
        authenticate(lambda code, url: None, Event(), session)
    assert 'private' not in str(error.value)
