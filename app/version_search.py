"""Поиск вариантов записи по открытым метаданным каталога Apple."""

import json
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlencode


@dataclass(frozen=True)
class TrackVersion:
    title: str
    artist: str
    album: str
    duration: str
    rating: str


def search_url(title, artist):
    params = {'term': f'{title.strip()} {artist.strip()}'.strip(), 'country': 'US',
              'media': 'music', 'entity': 'song', 'explicit': 'Yes', 'limit': 30}
    return 'https://itunes.apple.com/search?' + urlencode(params)


def normalized(value):
    return re.sub(r'[\W_]+', ' ', unicodedata.normalize('NFKC', value).casefold()).strip()


def parse_versions(data, title, artist):
    data = json.loads(data)
    if not isinstance(data, dict) or not isinstance(data.get('results'), list):
        raise ValueError('Каталог вернул ответ неожиданного формата.')

    versions = []
    seen = set()
    for entry in data['results']:
        if not isinstance(entry, dict) or entry.get('kind') != 'song':
            continue
        name, performer = entry.get('trackName'), entry.get('artistName')
        if not all(isinstance(value, str) and value.strip() for value in (name, performer)):
            continue
        identifier = entry.get('trackId')
        if isinstance(identifier, int):
            if identifier in seen:
                continue
            seen.add(identifier)
        album = entry.get('collectionName')
        duration = entry.get('trackTimeMillis')
        duration_text = '—'
        if type(duration) is int and duration > 0:
            minutes, seconds = divmod(duration // 1000, 60)
            duration_text = f'{minutes}:{seconds:02}'
        rating = entry.get('trackExplicitness')
        rating_text = 'Explicit' if rating == 'explicit' else 'Clean' if rating == 'cleaned' else '—'
        versions.append(TrackVersion(name, performer, album if isinstance(album, str) and album else '—',
                                     duration_text, rating_text))
    expected_title, expected_artist = normalized(title), normalized(artist)
    versions.sort(key=lambda version: (
        bool(expected_artist) and normalized(version.artist) != expected_artist,
        normalized(version.title) != expected_title,
    ))
    return versions
