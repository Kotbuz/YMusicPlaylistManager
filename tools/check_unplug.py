"""Интерактивная проверка восстановления после отключения тестового FAT32-носителя."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from app.collections import Collection
from app.download import save_playlist
from app.sync import build_plan
from app.volume import volume_identity
from tools.check_fat32 import TestClient, TestTrack, filesystem, require


def run(root):
    root = Path(root).resolve(strict=True)
    require(root.is_dir() and filesystem(root).upper() == 'FAT32', 'Нужна доступная папка на FAT32.')
    identity = volume_identity(root)
    folder = Path(tempfile.mkdtemp(prefix='ympm-unplug-test-', dir=root)).resolve(strict=True)
    require(folder.parent == root and folder.name.startswith('ympm-unplug-test-'), 'Неверная тестовая папка.')
    marker = folder / '.ympm-unplug-test-marker'
    marker.write_text('Изолированная проверка отключения', encoding='utf-8')
    first, second = TestTrack(201), TestTrack(202)
    client = TestClient([first])
    album = Collection('album', 'FAT32 Unplug Test', 'test-unplug')
    plan = build_plan(client, album, folder)
    saved = save_playlist(client, album, folder, lambda _: None, plan['keys'], parallelism=1)
    require(not saved.failed_keys, 'Не удалось подготовить тестовый файл.')
    original = next(plan['folder'].glob('*.mp3'))
    before = original.read_bytes()
    client.tracks.append(second)
    plan = build_plan(client, album, folder)
    real_rename = os.rename
    disconnected = False

    def interrupted_rename(source, destination):
        nonlocal disconnected
        print('READY_TO_DISCONNECT', flush=True)
        input()
        try:
            volume_identity(root)
        except (OSError, ValueError):
            disconnected = True
        else:
            raise RuntimeError('Носитель всё ещё доступен: отключение не подтверждено.')
        return real_rename(source, destination)

    with patch('app.download.os.rename', side_effect=interrupted_rename):
        result = save_playlist(client, album, folder, lambda _: None, plan['keys'], parallelism=1)
    require(disconnected and result.failed_keys == {'202:1'}, 'Отключение не подтверждено или не вызвало ожидаемую ошибку записи.')
    print('READY_TO_RECONNECT', flush=True)
    input()
    require(volume_identity(root) == identity, 'Подключён другой носитель; проверка и очистка остановлены.')
    recovered = build_plan(client, album, folder)
    require(recovered['existing'] == 2, 'После подключения не удалось восстановить обе записи.')
    require(original.read_bytes() == before, 'Исходный тестовый файл изменился.')
    require(not (plan['folder'] / '.ympm-operation.json').exists(), 'Журнал восстановления не очищен.')
    require(folder.parent == root and folder.name.startswith('ympm-unplug-test-') and marker.is_file(),
            'Не удалось подтвердить безопасность очистки тестовой папки.')
    shutil.rmtree(folder)
    print('OK: носитель отключён во время операции, индекс восстановлен, тестовая папка удалена.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    run(parser.parse_args().destination)
