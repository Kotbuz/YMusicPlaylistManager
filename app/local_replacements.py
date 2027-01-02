"""Локальные MP3 и привязки к трекам конкретного аккаунта."""

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from mutagen import MutagenError
from mutagen.mp3 import MP3

from app.integrity import digest, valid_digest
from app.naming import write_json
from app.settings import settings_path


@dataclass(frozen=True)
class LocalReplacement:
    path: Path
    checksum: str
    filename: str


def _directory(account):
    key = hashlib.sha256(str(account).encode('utf-8')).hexdigest()
    return settings_path().parent / 'local-replacements' / key


def load_replacements(account):
    directory = _directory(account)
    replacements = {}
    for path in directory.glob('track-*.json'):
        entry = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(entry, dict) or not valid_digest(entry.get('checksum'))
                or not isinstance(entry.get('filename'), str) or not isinstance(entry.get('track_id'), str)):
            raise ValueError('Некорректная запись локальной замены.')
        checksum = entry['checksum']
        replacements[entry['track_id']] = LocalReplacement(directory / f'{checksum}.mp3', checksum, entry['filename'])
    return replacements


def save_replacement(account, track_id, source):
    source = Path(source)
    if source.suffix.lower() != '.mp3' or not source.is_file():
        raise ValueError('Выберите существующий MP3-файл.')
    directory = _directory(account)
    track_id = str(track_id)
    key = hashlib.sha256(track_id.encode('utf-8')).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='import-', dir=directory) as work:
        copied = Path(work) / 'track.mp3'
        with source.open('rb') as original, copied.open('xb') as output:
            shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        try:
            if MP3(copied).info.length <= 0:
                raise ValueError('В файле нет звуковой дорожки MP3.')
        except MutagenError as exc:
            raise ValueError('Файл не удалось прочитать как MP3.') from exc
        checksum = digest(copied)
        destination = directory / f'{checksum}.mp3'
        if not destination.is_file() or destination.is_symlink() or digest(destination) != checksum:
            os.replace(copied, destination)
        entry = Path(work) / 'track.json'
        write_json(entry, {'track_id': track_id, 'checksum': checksum, 'filename': source.name})
        os.replace(entry, directory / f'track-{key}.json')
    return LocalReplacement(destination, checksum, source.name)
