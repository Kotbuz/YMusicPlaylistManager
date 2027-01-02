"""Сохранение прерванного задания и неудачных треков без учётных данных."""

import json
import os
import threading
from pathlib import Path

from app.collections import Collection
from app.naming import write_json


def describe_collection(client, collection):
    account = str(client.me.account.uid)
    if isinstance(collection, Collection):
        return {'type': collection.type, 'id': str(collection.identifier), 'account': account,
                'title': collection.title}
    owner = getattr(getattr(collection, 'owner', None), 'uid', None) or client.me.account.uid
    return {'type': 'playlist', 'id': str(collection.kind), 'owner': str(owner),
            'account': account, 'title': collection.title}


def resolve_collection(client, collections, descriptor):
    """Точное совпадение названия защищает от записи в другую папку."""
    for collection in collections:
        if describe_collection(client, collection) == descriptor:
            return collection
    return None


class WorkStore:
    def __init__(self, path=None):
        if path is None:
            base = os.environ.get('LOCALAPPDATA')
            if not base:
                raise RuntimeError('Не найдена папка локальных данных Windows.')
            path = Path(base) / 'YMusicPlaylistManager' / 'work-state.json'
        self.path = Path(path)
        self.lock = threading.RLock()
        self._read()

    def _read(self):
        if not self.path.exists():
            return {'version': 1, 'active': None, 'errors': []}
        value = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('version') != 1 or not isinstance(value.get('errors'), list):
            raise ValueError('Некорректный файл состояния загрузок.')
        active = value.get('active')
        if active is not None and (not isinstance(active, dict) or not isinstance(active.get('collections'), list)
                                   or not all(isinstance(item, dict) for item in active['collections'])
                                   or not isinstance(active.get('root'), str) or not isinstance(active.get('volume'), dict)):
            raise ValueError('Некорректное прерванное задание.')
        for error in value['errors']:
            if (not isinstance(error, dict) or not isinstance(error.get('collection'), dict)
                    or not isinstance(error.get('root'), str) or not isinstance(error.get('snapshot'), list)
                    or not isinstance(error.get('volume'), dict)
                    or not all(isinstance(item, str) for item in error['snapshot'])
                    or not isinstance(error.get('tracks'), dict)
                    or not all(isinstance(key, str) and (isinstance(reason, str) or
                           (isinstance(reason, dict) and all(isinstance(value, str) for value in reason.values())))
                               for key, reason in error['tracks'].items())):
                raise ValueError('Некорректная запись ошибки загрузки.')
        return value

    def _write(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.path, state)

    def snapshot(self):
        with self.lock:
            return self._read()

    def set_active(self, root, collections, volume):
        with self.lock:
            state = self._read()
            state['active'] = {'root': root, 'collections': collections, 'volume': volume}
            self._write(state)

    def finish_active(self):
        with self.lock:
            state = self._read()
            state['active'] = None
            self._write(state)

    def record_result(self, descriptor, root, volume, snapshot, key, status, error_type=''):
        if status not in ('success', 'failed', 'unavailable'):
            return
        with self.lock:
            state = self._read()
            def same(entry):
                return (entry['collection'] == descriptor and entry['root'] == root
                        and entry.get('volume') == volume and entry['snapshot'] == snapshot)
            batch = next((entry for entry in state['errors'] if same(entry)), None)
            if status != 'failed' and (batch is None or key not in batch['tracks']):
                return
            if status == 'failed':
                if batch is None:
                    batch = {'collection': descriptor, 'root': root, 'volume': volume,
                             'snapshot': list(snapshot), 'tracks': {}}
                    state['errors'].append(batch)
                batch['tracks'][key] = error_type
            else:
                batch['tracks'].pop(key, None)
                if not batch['tracks']:
                    state['errors'].remove(batch)
            self._write(state)

    def clear_errors(self):
        with self.lock:
            state = self._read()
            state['errors'] = []
            self._write(state)
