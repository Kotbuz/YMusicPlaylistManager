"""Проверка версии и загрузка установщика из публичного релиза GitHub."""

import hashlib
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

REPOSITORY = 'Kotbuz/YMusicPlaylistManager'
API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
DOWNLOAD = f'https://github.com/{REPOSITORY}/releases/download'
TIMEOUT = (5, 15)
CHECKSUM_LIMIT = 8192
INSTALLER_LIMIT = 512 * 1024 * 1024


def verify_redirect(response, **_):
    if response.is_redirect:
        target = urlsplit(urljoin(response.url, response.headers['Location']))
        host = target.hostname or ''
        if target.scheme != 'https' or not (
            host in {'github.com', 'api.github.com'} or host.endswith('.githubusercontent.com')
        ):
            raise ValueError('GitHub перенаправил запрос на неподдерживаемый адрес.')


def version_parts(version):
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}', version):
        raise ValueError('Некорректный номер версии.')
    parts = tuple(map(int, version.split('.')))
    if max(parts) > 65535:
        raise ValueError('Некорректный номер версии.')
    return parts


def current_version():
    path = Path(__file__).with_name('build-version.txt')
    return path.read_text(encoding='ascii').strip() if path.is_file() else '0.0.0'


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    size: int | None

    @property
    def installer_name(self):
        return f'YMusicPlaylistManager-Setup-{self.version}.exe'


def check_latest(installed):
    with requests.get(API, headers={'Accept': 'application/vnd.github+json'},
                      timeout=TIMEOUT, hooks={'response': verify_redirect}) as response:
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
    tag = data['tag_name']
    if data['draft'] or data['prerelease'] or not tag.startswith('v'):
        return None
    version = tag[1:]
    if version_parts(version) <= version_parts(installed):
        return None
    prefix = f'{DOWNLOAD}/{tag}/'
    assets = {asset['name']: asset for asset in data['assets']
              if asset['browser_download_url'] == prefix + asset['name']}
    installer = assets.get(f'YMusicPlaylistManager-Setup-{version}.exe', {})
    size = installer.get('size')
    if not isinstance(size, int) or not 0 < size <= INSTALLER_LIMIT or 'SHA256SUMS.txt' not in assets:
        size = None
    return Release(version, data.get('body') or '', size)


def download_installer(release, progress):
    if release.size is None:
        raise ValueError('В релизе нет установщика с контрольной суммой.')
    prefix = f'{DOWNLOAD}/v{release.version}/'
    hooks = {'response': verify_redirect}
    with requests.get(prefix + 'SHA256SUMS.txt', stream=True, timeout=TIMEOUT, hooks=hooks) as response:
        response.raise_for_status()
        lines = bytearray()
        for chunk in response.iter_content(4096):
            lines.extend(chunk)
            if len(lines) > CHECKSUM_LIMIT:
                raise ValueError('Файл контрольных сумм слишком большой.')
    hashes = [match[1].lower() for line in lines.decode('ascii').splitlines()
              if (match := re.fullmatch(r'([a-fA-F0-9]{64})\s+\*?(.+)', line))
              and match[2] == release.installer_name]
    if len(hashes) != 1:
        raise ValueError('Контрольная сумма установщика отсутствует или указана несколько раз.')

    # Отдельная временная папка исключает повторное использование прерванной загрузки.
    directory = Path(tempfile.mkdtemp(prefix='ympm-update-'))
    installer = directory / release.installer_name
    try:
        digest = hashlib.sha256()
        received = 0
        with requests.get(prefix + installer.name, stream=True, timeout=TIMEOUT, hooks=hooks) as response:
            response.raise_for_status()
            with installer.open('xb') as output:
                for chunk in response.iter_content(256 * 1024):
                    received += len(chunk)
                    if received > release.size:
                        raise ValueError('Размер установщика превышает указанный в релизе.')
                    digest.update(chunk)
                    output.write(chunk)
                    progress(received * 100 // release.size)
        if received != release.size or digest.hexdigest() != hashes[0]:
            raise ValueError('Установщик не прошёл проверку контрольной суммы.')
        return installer
    except Exception:
        installer.unlink(missing_ok=True)
        directory.rmdir()
        raise
