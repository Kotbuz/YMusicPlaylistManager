"""Проверка выбора релиза и целостности установщика без обращения к сети."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app import updates


def response(chunks=()):
    result = MagicMock()
    result.__enter__.return_value = result
    result.iter_content.return_value = iter(chunks)
    return result


class UpdateTests(unittest.TestCase):
    def test_numeric_version_and_required_assets(self):
        prefix = f'{updates.DOWNLOAD}/v1.10.0/'
        metadata = response()
        metadata.json.return_value = {
            'tag_name': 'v1.10.0', 'draft': False, 'prerelease': False, 'body': 'Обновление',
            'assets': [
                {'name': name, 'size': 100, 'browser_download_url': prefix + name}
                for name in ('YMusicPlaylistManager-Setup-1.10.0.exe', 'SHA256SUMS.txt')
            ],
        }
        with patch.object(updates.requests, 'get', return_value=metadata):
            self.assertEqual(updates.check_latest('1.9.9').size, 100)
            self.assertIsNone(updates.check_latest('1.10.0'))
            self.assertIsNone(updates.check_latest('2.0.0'))
            metadata.json.return_value['assets'].pop()
            self.assertIsNone(updates.check_latest('1.9.9').size)

    def test_download_checks_digest_before_returning_installer(self):
        content = b'installer fixture'
        release = updates.Release('1.2.3', '', len(content))
        digest = hashlib.sha256(content).hexdigest()
        for expected in (digest, '0' * 64):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as root:
                checksum = f'{expected}  {release.installer_name}\n'.encode('ascii')
                directory = Path(root) / 'update'
                directory.mkdir()
                with patch.object(updates.tempfile, 'mkdtemp', return_value=str(directory)), \
                     patch.object(updates.requests, 'get', side_effect=[response([checksum]), response([content])]):
                    if expected == digest:
                        path = updates.download_installer(release, lambda _: None)
                        self.assertEqual(path.read_bytes(), content)
                        self.assertEqual(list(directory.iterdir()), [path])
                    else:
                        with self.assertRaisesRegex(ValueError, 'контрольной суммы'):
                            updates.download_installer(release, lambda _: None)
                        self.assertFalse(directory.exists())
