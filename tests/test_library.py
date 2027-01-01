from types import SimpleNamespace as Obj

from app.library import load_library


class Client:
    def users_likes_tracks(self):
        return Obj(tracks=[Obj(id=1, track_id='1:7'), Obj(id=2, track_id='2')])

    def tracks(self, ids):
        return [Obj(id=1, title='Песня', artists=[Obj(name='Исполнитель')])]

    def users_likes_albums(self):
        return [Obj(album=Obj(title='Альбом', artists=[Obj(name='Автор')])), Obj(album=None)]

    def users_likes_playlists(self):
        return [Obj(playlist=Obj(title='Подборка', owner=Obj(uid=12), kind=3))]

    def landing(self, blocks):
        ready = Obj(type='personal-playlist', data=Obj(data=Obj(title='Премьера', owner=Obj(uid=12), kind=4)))
        unsupported = Obj(type='mix-link', data=Obj())
        return Obj(blocks=[Obj(entities=[ready, unsupported])])


def test_library_categories_and_incomplete_data():
    sections = load_library(Client())
    assert [s['title'] for s in sections] == ['Понравившиеся треки', 'Сохранённые альбомы',
                                              'Сохранённые подборки', 'Доступные подборки Яндекса']
    assert sections[0]['entries'][0]['text'] == 'Исполнитель — Песня'
    assert 'название недоступно' in sections[0]['entries'][1]['text']
    assert sections[0]['note']
    assert sections[1]['entries'][0]['text'] == 'Автор — Альбом'
    assert sections[1]['note']
    assert sections[2]['entries'][0]['playlist'].kind == 3
    assert sections[3]['entries'][0]['playlist'].kind == 4
    assert sections[3]['note']


def test_category_error_does_not_hide_other_categories():
    client = Client()
    def fail():
        raise ConnectionError('secret not displayed')
    client.users_likes_albums = fail
    sections = load_library(client)
    assert sections[0]['entries'] and sections[2]['entries']
    assert sections[1]['note'] == 'Раздел недоступен: ConnectionError'


def test_playlist_without_owner_is_not_selectable():
    client = Client()
    client.users_likes_playlists = lambda: [Obj(playlist=Obj(title='Неполная', owner=None, kind=1))]
    entry = load_library(client)[2]['entries'][0]
    assert entry['playlist'] is None
    assert 'нет данных' in entry['text']
