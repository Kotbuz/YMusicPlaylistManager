"""Проверка того, что выбранная папка осталась на том же носителе."""

import ctypes
import os
from pathlib import Path


def volume_identity(path):
    directory = Path(path).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError('Папка назначения недоступна.')
    if os.name != 'nt':
        return {'device': str(directory.stat().st_dev)}
    serial = ctypes.c_uint32()
    filesystem = ctypes.create_unicode_buffer(256)
    if not ctypes.windll.kernel32.GetVolumeInformationW(
        str(Path(directory.anchor)), None, 0, ctypes.byref(serial), None, None, filesystem, len(filesystem)
    ):
        raise ctypes.WinError()
    return {'serial': str(serial.value), 'filesystem': filesystem.value}
