"""Локальные настройки и доступ к системному хранилищу учётных данных."""

import json
import os
from pathlib import Path

from app.naming import write_json

SERVICE = 'YMusicPlaylistManager'
ACCOUNT = 'yandex-music-token'


def settings_path():
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise RuntimeError('Не найдена папка локальных данных Windows (LOCALAPPDATA).')
    return Path(base) / SERVICE / 'settings.json'


def load_settings():
    path = settings_path()
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Некорректный формат настроек.')
    return data


def save_directory(directory):
    data = load_settings()
    data['directory'] = directory
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data)


def save_auto_update_check(enabled):
    data = load_settings()
    data['auto_update_check'] = enabled
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data)


def load_parallelism():
    value = load_settings().get('parallelism', 3)
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 8 else 3


def save_parallelism(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 8:
        raise ValueError('Число параллельных загрузок должно быть от 1 до 8.')
    data = load_settings()
    data['parallelism'] = value
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data)


def load_token():
    import keyring
    return keyring.get_password(SERVICE, ACCOUNT)


def save_token(token):
    import keyring
    keyring.set_password(SERVICE, ACCOUNT, token)


def delete_token():
    import keyring
    from keyring.errors import PasswordDeleteError
    try:
        keyring.delete_password(SERVICE, ACCOUNT)
    except PasswordDeleteError:
        if keyring.get_password(SERVICE, ACCOUNT) is not None:
            raise
