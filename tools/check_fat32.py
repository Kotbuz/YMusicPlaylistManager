"""Изолированная проверка файловых операций на FAT32 без доступа к музыке."""

import argparse
import ctypes
import errno
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.collections import Collection
from app.main import save_playlist
from app.shuffle import apply_shuffle, build_shuffle_plan
from app.sync import apply_deletions, build_plan


class TestInfo:
    codec = 'mp3'
    bitrate_in_kbps = 128

    def __init__(self, track):
        self.track = track

    def download(self, path):
        self.track.calls += 1
        if self.track.fail:
            raise OSError('Искусственная ошибка загрузки')
        if self.track.barrier:
            self.track.barrier.wait(timeout=10)
        # Это не аудио: проверяются только файловые операции и теги.
        Path(path).write_bytes(b'YMPM FAT32 TEST DATA')
        if self.track.cancel:
            self.track.cancel.set()


class TestTrack:
    def __init__(self, identifier, *, fail=False, cancel=None, barrier=None):
        self.id = identifier
        self.title = f'Test {identifier}'
        self.artists = [SimpleNamespace(name='Test Artist')]
        self.albums = []
        self.fail = fail
        self.cancel = cancel
        self.barrier = barrier
        self.calls = 0

    def get_download_info(self):
        return [TestInfo(self)]


class TestClient:
    me = SimpleNamespace(account=SimpleNamespace(uid=987654321))

    def __init__(self, tracks):
        self.tracks = tracks

    def albums_with_tracks(self, album_id):
        return SimpleNamespace(track_count=len(self.tracks), volumes=[self.tracks])


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run_scenarios(root, report=print):
    """Использует только новый изолированный каталог внутри root."""
    root = Path(root).resolve(strict=True)
    require(root.is_dir(), 'Тестовое назначение не является папкой.')
    with tempfile.TemporaryDirectory(prefix='ympm-fat32-test-', dir=root) as temporary:
        folder = Path(temporary).resolve(strict=True)
        require(folder.parent == root and folder.name.startswith('ympm-fat32-test-'),
                'Не удалось проверить расположение тестовой папки.')
        report('Создана отдельная временная папка для тестовых данных.')

        first, second = TestTrack(1), TestTrack(2, fail=True)
        client = TestClient([first, second])
        album = Collection('album', 'FAT32 Test', 'test-1')
        plan = build_plan(client, album, folder)
        result = save_playlist(client, album, folder, lambda _: None, plan['keys'])
        require(result.failed_keys == {'2:1'} and first.calls == 1 and second.calls == 1,
                'Не прошла проверка сохранения и регистрации ошибки.')
        require(build_plan(client, album, folder)['existing'] == 1, 'Файл не попал в индекс.')
        report('OK: сохранение и обнаружение ошибки.')

        second.fail = False
        result = save_playlist(client, album, folder, lambda _: None, plan['keys'], only_keys=result.failed_keys)
        require(not result.failed_keys and first.calls == 1 and second.calls == 2,
                'Повтор затронул лишние треки или не устранил ошибку.')
        require(build_plan(client, album, folder)['existing'] == 2, 'Повтор не сохранил файл.')
        report('OK: повтор только неудачного трека.')

        client.tracks = [second]
        plan = build_plan(client, album, folder)
        require(len(plan['deletes']) == 1, 'Не обнаружен удалённый из альбома трек.')
        names = apply_deletions(client, plan)
        require(len(names) == 1 and not (plan['folder'] / names[0]).exists(),
                'Подтверждённое удаление не выполнено.')
        require(build_plan(client, album, folder)['existing'] == 1,
                'Индекс после удаления некорректен.')
        report('OK: план синхронизации, удаление и повторная проверка индекса.')

        shuffled = build_shuffle_plan(plan['folder'])
        require(apply_shuffle(shuffled) == 1, 'Не удалось перемешать тестовый файл.')
        require(build_plan(client, album, folder)['existing'] == 1,
                'Индекс после перемешивания некорректен.')
        report('OK: переименование и сохранение индекса.')

        cancel = threading.Event()
        track = TestTrack(3, cancel=cancel)
        other = TestTrack(4)
        cancel_client = TestClient([track, other])
        cancel_album = Collection('album', 'FAT32 Cancel Test', 'test-2')
        plan = build_plan(cancel_client, cancel_album, folder)
        result = save_playlist(cancel_client, cancel_album, folder, lambda _: None, plan['keys'], cancel=cancel, parallelism=1)
        require(result.cancelled and not result.failed_keys and other.calls == 0,
                'Отмена не остановила обработку треков.')
        require(not list(plan['folder'].glob('*.mp3')) and not (plan['folder'] / '.ympm-operation.json').exists(),
                'После отмены остался незавершённый конечный файл.')
        report('OK: отмена во время тестовой загрузки и очистка временного файла.')

        cancel.clear()
        track.cancel = None
        result = save_playlist(cancel_client, cancel_album, folder, lambda _: None, plan['keys'], cancel=cancel)
        require(not result.cancelled and not result.failed_keys and build_plan(cancel_client, cancel_album, folder)['existing'] == 2,
                'Повторная синхронизация после отмены не завершилась.')
        report('OK: последующая синхронизация после отмены.')

        barrier = threading.Barrier(3)
        parallel_client = TestClient([TestTrack(i, barrier=barrier) for i in (5, 6, 7)])
        parallel_album = Collection('album', 'FAT32 Parallel Test', 'test-3')
        plan = build_plan(parallel_client, parallel_album, folder)
        result = save_playlist(parallel_client, parallel_album, folder, lambda _: None, plan['keys'], parallelism=3)
        require(not result.failed_keys and build_plan(parallel_client, parallel_album, folder)['existing'] == 3,
                'Не прошла проверка трёх параллельных операций.')
        report('OK: три параллельных трека и последовательное обновление индекса.')

        from yandex_music import DownloadInfo

        class StreamTrack(TestTrack):
            def get_download_info(self):
                info = DownloadInfo('mp3', 128, False, False, 'https://invalid.example/info', False,
                                    client=SimpleNamespace(request=SimpleNamespace(proxies=None)))
                info.direct_link = 'https://invalid.example/audio'
                return [info]

        class Response:
            headers = {'Content-Length': '8'}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def raise_for_status(self):
                pass
            def iter_content(self, chunk_size):
                yield b'testdata'

        stream_client = TestClient([StreamTrack(8), StreamTrack(9)])
        stream_album = Collection('album', 'FAT32 Stream Test', 'test-4')
        plan = build_plan(stream_client, stream_album, folder)
        events = []
        with patch('app.transfer.requests.get', side_effect=lambda *args, **kwargs: Response()):
            result = save_playlist(stream_client, stream_album, folder, lambda _: None, plan['keys'],
                                   parallelism=2, on_transfer=events.append)
        require(not result.failed_keys and build_plan(stream_client, stream_album, folder)['existing'] == 2,
                'Не прошла потоковая запись тестовых данных.')
        require(len({event['id'] for event in events if event.get('phase') == 'downloading'
                     and event.get('bytes') == 8}) == 2,
                'Не получены данные о прогрессе потоковой записи.')
        report('OK: потоковая запись и события прогресса для двух треков.')
    report('Временная тестовая папка удалена.')


def run_space_fault_scenarios(root, report=print):
    """Воспроизводит ошибки заполненного носителя без расходования его места."""
    root = Path(root).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='ympm-fat32-space-', dir=root) as temporary:
        folder = Path(temporary).resolve(strict=True)
        require(folder.parent == root and folder.name.startswith('ympm-fat32-space-'),
                'Не удалось проверить расположение тестовой папки.')
        first, second = TestTrack(101), TestTrack(102)
        client = TestClient([first])
        album = Collection('album', 'FAT32 Space Test', 'test-space')
        plan = build_plan(client, album, folder)
        result = save_playlist(client, album, folder, lambda _: None, plan['keys'], parallelism=1)
        require(not result.failed_keys, 'Не удалось подготовить исходный файл.')
        original = next(plan['folder'].glob('*.mp3'))
        before = original.read_bytes()
        client.tracks.append(second)
        plan = build_plan(client, album, folder)

        class FullInfo(TestInfo):
            def download(self, path):
                Path(path).write_bytes(b'partial test data')
                raise OSError(errno.ENOSPC, 'Тест: на носителе нет места')

        second.get_download_info = lambda: [FullInfo(second)]
        reasons = []
        result = save_playlist(client, album, folder, lambda _: None, plan['keys'],
                               parallelism=1, on_track_result=lambda key, status, reason: reasons.append((key, status, reason)))
        require(result.failed_keys == {'102:1'} and any(
            key == '102:1' and reason.get('code') == 'space'
            for key, status, reason in reasons if status == 'failed' and isinstance(reason, dict)),
            'Ошибка нехватки места при записи не распознана.')
        require(original.read_bytes() == before and not list(plan['folder'].glob('.ympm-*.tmp')),
                'Исходный файл изменён или временный файл не удалён.')
        require(build_plan(client, album, folder)['existing'] == 1, 'Индекс после ошибки записи повреждён.')
        report('OK: нехватка места во время записи: исходный файл и индекс сохранены.')

        second.get_download_info = lambda: [TestInfo(second)]
        with patch('app.download.write_json', side_effect=OSError(errno.ENOSPC, 'Тест: на носителе нет места')):
            result = save_playlist(client, album, folder, lambda _: None, plan['keys'], parallelism=1)
        require(result.failed_keys == {'102:1'} and (plan['folder'] / '.ympm-operation.json').is_file(),
                'После ошибки записи индекса не сохранён журнал восстановления.')
        recovered = build_plan(client, album, folder)
        require(recovered['existing'] == 2 and not (plan['folder'] / '.ympm-operation.json').exists()
                and original.read_bytes() == before,
                'Не удалось восстановить индекс после ошибки записи.')
        report('OK: нехватка места при обновлении индекса: журнал восстановил обе записи.')
    report('Временная папка проверки нехватки места удалена.')


def filesystem(root):
    if os.name != 'nt':
        raise RuntimeError('Проверка файловой системы доступна только в Windows.')
    path = Path(root).resolve(strict=True)
    volume = Path(path.anchor)
    buffer = ctypes.create_unicode_buffer(256)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(str(volume), None, 0, None, None, None, buffer, len(buffer))
    if not ok:
        raise ctypes.WinError()
    return buffer.value


def main():
    parser = argparse.ArgumentParser(description='Проверка приложения в отдельной временной папке на FAT32.')
    parser.add_argument('destination', help='Путь к папке на FAT32-носителе')
    args = parser.parse_args()
    kind = filesystem(args.destination)
    require(kind.upper() == 'FAT32', f'Ожидалась FAT32, обнаружена файловая система: {kind}.')
    print(f'Файловая система: {kind}')
    run_scenarios(args.destination)
    run_space_fault_scenarios(args.destination)
    print('Все изолированные проверки пройдены.')


if __name__ == '__main__':
    main()
