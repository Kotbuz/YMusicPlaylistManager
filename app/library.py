"""Чтение разделов коллекции без изменения пользовательских данных."""

from app.collections import Collection


def _playlist_row(playlist):
    title = getattr(playlist, 'title', None) or 'Без названия'
    owner = getattr(getattr(playlist, 'owner', None), 'uid', None)
    kind = getattr(playlist, 'kind', None)
    valid = owner is not None and kind is not None
    return {'text': title if valid else title + ' (нет данных для синхронизации)',
            'playlist': playlist if valid else None}


def load_library(client, report=lambda message: None):
    """Ошибки отдельных разделов не скрывают результаты остальных разделов."""
    sections = []

    def add_section(title, load):
        report('Загрузка: ' + title)
        try:
            entries, note = load()
            sections.append({'title': title, 'entries': entries, 'note': note})
        except Exception as exc:
            sections.append({'title': title, 'entries': [],
                             'note': f'Раздел недоступен: {type(exc).__name__}'})

    def liked_tracks():
        likes = client.users_likes_tracks()
        if likes is None or getattr(likes, 'tracks', None) is None:
            raise ValueError('Список понравившихся треков не получен.')
        items = list(likes.tracks)
        labels, errors = {}, 0
        for start in range(0, len(items), 100):
            batch = items[start:start + 100]
            try:
                tracks = client.tracks([str(item.track_id) for item in batch])
                if tracks is None:
                    raise ValueError('Треки не получены.')
                for track in tracks:
                    if track is None:
                        continue
                    artists = ', '.join(a.name for a in (getattr(track, 'artists', None) or []) if a.name)
                    labels[str(track.id)] = (artists + ' — ' if artists else '') + (track.title or 'Без названия')
            except Exception:
                errors += 1
        entries = [{'text': labels.get(str(item.id), f'Трек {item.id} (название недоступно)'), 'playlist': None}
                   for item in items]
        note = 'Не удалось получить названия части треков.' if errors or any(str(i.id) not in labels for i in items) else ''
        return entries, note

    def albums():
        likes = client.users_likes_albums()
        if likes is None:
            raise ValueError('Список альбомов не получен.')
        result, missing = [], 0
        for like in likes:
            album = getattr(like, 'album', None)
            if album is None:
                missing += 1
                continue
            artists = ', '.join(a.name for a in (getattr(album, 'artists', None) or []) if a.name)
            text = (artists + ' — ' if artists else '') + (album.title or 'Без названия')
            album_id = getattr(album, 'id', None)
            result.append({'text': text, 'playlist': Collection('album', text, str(album_id), getattr(album, 'track_count', None)) if album_id is not None else None})
        return result, 'Часть альбомов недоступна.' if missing else ''

    def saved_playlists():
        likes = client.users_likes_playlists()
        if likes is None:
            raise ValueError('Список подборок не получен.')
        playlists = [getattr(like, 'playlist', None) for like in likes]
        return ([_playlist_row(p) for p in playlists if p is not None],
                'Часть подборок недоступна.' if any(p is None for p in playlists) else '')

    def recommendations():
        landing = client.landing(['personalplaylists', 'playlists'])
        if landing is None or getattr(landing, 'blocks', None) is None:
            raise ValueError('Подборки не получены.')
        entries, unknown = [], 0
        for block in landing.blocks:
            for entity in getattr(block, 'entities', None) or []:
                data = getattr(entity, 'data', None)
                if getattr(entity, 'type', None) == 'personal-playlist':
                    data = getattr(data, 'data', None)
                if data is not None and getattr(data, 'title', None):
                    entries.append(_playlist_row(data))
                else:
                    unknown += 1
        return entries, 'Часть подборок не поддерживается библиотекой.' if unknown else ''

    add_section('Понравившиеся треки', liked_tracks)
    if not sections[-1]['note'].startswith('Раздел недоступен:'):
        sections[-1]['collection'] = Collection('likes', 'Мне нравится', 'likes', len(sections[-1]['entries']))
    add_section('Сохранённые альбомы', albums)
    add_section('Сохранённые подборки', saved_playlists)
    add_section('Доступные подборки Яндекса', recommendations)
    return sections
