import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.collections import Collection
from app.download import save_playlist
from app.integrity import begin_operation, digest, recover_operation
from app.local_replacements import load_replacements, save_replacement
from app.sync import build_plan, read_index


def mp3_fixture(payload=0):
    # Синтетические кадры для проверки формата; музыкальных данных нет.
    return (b'\xff\xfb\x90\x64' + bytes([payload]) * 413) * 5


class Client:
    me = SimpleNamespace(account=SimpleNamespace(uid=42))

    def albums_with_tracks(self, _):
        track = SimpleNamespace(id=1, title='Тест', artists=[], albums=[], available=False)
        return SimpleNamespace(track_count=1, volumes=[[track]])


def test_local_source_is_reused_and_only_managed_file_is_replaced():
    client = Client()
    album = Collection('album', 'Альбом', '123')
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
        root = Path(root)
        with patch('app.local_replacements.settings_path', return_value=root / 'settings.json'):
            source = root / 'first.mp3'
            source.write_bytes(mp3_fixture())
            first = save_replacement(42, 1, source)
            source.unlink()
            assert load_replacements(43) == {}
            replacements = load_replacements(42)
            assert replacements['1'] == first
            result = save_playlist(client, album, root, lambda _: None, replacements=replacements)
            assert not result.failed_keys
            plan = build_plan(client, album, root, replacements=replacements)
            folder, index = plan['folder'], plan['index']
            target = folder / index['tracks']['1:1']
            assert index['local_replacements']['1:1'] == first.checksum
            assert plan['existing'] == 1 and not plan['replace']
            old_digest = digest(target)

            source.write_bytes(mp3_fixture(1))
            second = save_replacement(42, 1, source)
            replacements = load_replacements(42)
            plan = build_plan(client, album, root, replacements=replacements)
            assert plan['replace'] == {'1:1': target.name}
            result = save_playlist(client, album, root, lambda _: None,
                                   replacements=replacements, replace_existing=plan['replace'])
            assert 'Заменено локальными MP3: 1' in result.summary
            assert digest(target) != old_digest
            assert read_index(folder)['local_replacements']['1:1'] == second.checksum

            target.write_bytes(b'edited manually')
            save_playlist(client, album, root, lambda _: None, replacements={'1': first})
            assert target.read_bytes() == b'edited manually'


def test_rejects_non_audio_file_and_preserves_previous_mapping():
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
        root = Path(root)
        with patch('app.local_replacements.settings_path', return_value=root / 'settings.json'):
            source = root / 'track.mp3'
            source.write_bytes(mp3_fixture())
            first = save_replacement(42, 1, source)
            source.write_bytes(b'not an MP3')
            with pytest.raises(ValueError, match='MP3'):
                save_replacement(42, 1, source)
            assert load_replacements(42)['1'] == first


def test_recover_replacement_persists_source_fingerprint():
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
        folder = Path(root)
        old, staged = folder / 'track.mp3', folder / '.ympm-staged.tmp'
        old.write_bytes(b'old')
        staged.write_bytes(b'new')
        old_digest, new_digest = digest(old), digest(staged)
        index = {'version': 1, 'tracks': {'1:1': old.name}, 'fingerprints': {'1:1': old_digest}}
        begin_operation(folder, {'kind': 'replace', 'key': '1:1', 'name': old.name,
                                 'temp': staged.name, 'digest': new_digest,
                                 'previous_digest': old_digest, 'source': '1' * 64})
        recover_operation(folder, index)
        assert old.read_bytes() == b'new'
        assert read_index(folder)['local_replacements'] == {'1:1': '1' * 64}
