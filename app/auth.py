"""Вход через подтверждение устройства в Яндекс ID."""

import time
import uuid

import requests

# Идентификатор клиента из предоставленной пользователем библиотеки yandex-music-api.
CLIENT_ID = '23cabbbdc6cd418abb4b39c32c41195d'
CLIENT_SECRET = '53bc75238f0c4d08a118e51fe9203300'
VERIFY_URL = 'https://oauth.yandex.ru/device'
BASE_URL = 'https://oauth.yandex.ru'


class AuthError(Exception):
    pass


def authenticate(on_code, cancelled, session=None):
    """Ожидание выполняется в фоновом потоке; токены не выводятся в журнал."""
    session = session or requests.Session()
    try:
        response = session.post(BASE_URL + '/device/code', data={
            'client_id': CLIENT_ID, 'device_id': str(uuid.uuid4()),
            'device_name': 'YMusic Playlist Manager',
        }, timeout=15)
        response.raise_for_status()
        data = response.json()
        user_code, device_code = data['user_code'], data['device_code']
        if not isinstance(user_code, str) or not user_code or not isinstance(device_code, str) or not device_code:
            raise AuthError('Яндекс вернул некорректный код подтверждения.')
        interval = max(1.0, min(float(data.get('interval', 5)), 30.0))
        lifetime = max(1.0, min(float(data.get('expires_in', 600)), 900.0))
        on_code(user_code, VERIFY_URL)
        deadline = time.monotonic() + lifetime
        while time.monotonic() < deadline:
            if cancelled.wait(min(interval, max(0, deadline - time.monotonic()))):
                raise AuthError('Вход отменён.')
            if time.monotonic() >= deadline:
                break
            response = session.post(BASE_URL + '/token', data={
                'grant_type': 'device_code', 'code': device_code,
                'client_id': CLIENT_ID, 'client_secret': CLIENT_SECRET,
            }, timeout=15)
            data = response.json()
            if data.get('error') == 'authorization_pending':
                continue
            if data.get('error') == 'slow_down':
                interval += 5
                continue
            if data.get('error'):
                raise AuthError('Яндекс отклонил вход или срок кода истёк. Попробуйте снова.')
            response.raise_for_status()
            token = data.get('access_token')
            if not isinstance(token, str) or not token:
                raise AuthError('Яндекс не вернул токен доступа.')
            if cancelled.is_set():
                raise AuthError('Вход отменён.')
            return token
        raise AuthError('Срок действия кода истёк. Попробуйте снова.')
    except requests.RequestException as exc:
        raise AuthError('Не удалось связаться с Яндексом. Проверьте подключение к интернету.') from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise AuthError('Не удалось обработать ответ Яндекса.') from exc
    finally:
        session.close()
