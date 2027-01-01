"""Единое представление плейлистов, альбомов и понравившихся треков."""

from dataclasses import dataclass
from types import SimpleNamespace

from app.files import safe_name


@dataclass(frozen=True)
class Collection:
    type: str
    title: str
    identifier: str
    track_count: int | None = None


class AlbumTrack:
    def __init__(self, track):
        self.id = track.id
        self.track = track

    def fetch_track(self):
        return self.track


def collection_location(client, collection, root):
    from pathlib import Path
    owner = client.me.account.uid
    if collection.type == 'likes':
        name = f'Mne nravitsya [likes-{safe_name(str(owner))}]'
    elif collection.type == 'album':
        name = f'{safe_name(collection.title)} [album-{safe_name(collection.identifier)}]'
    else:
        raise ValueError('Неизвестный тип коллекции.')
    return owner, Path(root) / name


def fetch_collection(client, collection, owner):
    if not isinstance(collection, Collection):
        return client.users_playlists(collection.kind, owner), True
    if collection.type == 'likes':
        likes = client.users_likes_tracks()
        if likes is None or getattr(likes, 'tracks', None) is None:
            raise ValueError('Не удалось получить понравившиеся треки.')
        tracks = list(likes.tracks)
        # Отдельного надёжного общего количества ответ не предоставляет.
        return SimpleNamespace(tracks=tracks, track_count=len(tracks)), False
    if collection.type == 'album':
        album = client.albums_with_tracks(collection.identifier)
        if album is None or getattr(album, 'volumes', None) is None:
            raise ValueError('Не удалось получить состав альбома.')
        tracks = []
        for volume in album.volumes:
            if volume is None:
                raise ValueError('Неполный состав альбома.')
            for track in volume:
                if track is None or getattr(track, 'id', None) is None:
                    raise ValueError('Неполный состав альбома.')
                tracks.append(AlbumTrack(track))
        return SimpleNamespace(tracks=tracks, track_count=getattr(album, 'track_count', None)), True
    raise ValueError('Неизвестный тип коллекции.')
