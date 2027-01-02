import json
from urllib.parse import parse_qs, urlsplit

import pytest

from app.version_search import parse_versions, search_url


def test_search_passes_title_and_artist_as_one_encoded_query():
    url = urlsplit(search_url('Море & небо', 'Исполнитель'))
    assert url.hostname == 'itunes.apple.com'
    assert parse_qs(url.query)['term'] == ['Море & небо Исполнитель']
    assert parse_qs(url.query)['explicit'] == ['Yes']


def test_alternate_editions_are_kept_and_explicit_is_only_reported_when_supplied():
    def song(track_id, artist, album, rating=None):
        return {'kind': 'song', 'trackId': track_id, 'trackName': 'Название', 'artistName': artist,
                'collectionName': album, 'trackTimeMillis': 185200, 'trackExplicitness': rating}

    original = song(3, 'Исполнитель', 'Первый альбом', 'explicit')
    cleaned = song(4, 'Исполнитель', 'Второй альбом', 'cleaned')
    live = song(5, 'Исполнитель', 'Live', 'notExplicit')
    payload = json.dumps({'results': [song(2, 'Другой артист', 'Каверы'), original, cleaned, live, original,
                                      {'kind': 'music-video'}, None]})
    versions = parse_versions(payload, 'Название', 'Исполнитель')
    assert [version.album for version in versions] == ['Первый альбом', 'Второй альбом', 'Live', 'Каверы']
    assert [version.rating for version in versions] == ['Explicit', 'Clean', '—', '—']
    assert all(version.duration == '3:05' for version in versions)


def test_unexpected_api_response_is_distinct_from_no_matches():
    assert parse_versions('{"results":[]}', 'Трек', '') == []
    with pytest.raises(ValueError, match='формата'):
        parse_versions('{"error":"unavailable"}', 'Трек', '')
