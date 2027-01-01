# Конфигурация сборки PyInstaller для Windows.
from PyInstaller.utils.hooks import collect_entry_point, copy_metadata

entry_data, entry_modules = collect_entry_point('keyring.backends')

a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[],
    datas=entry_data + copy_metadata('keyring') + [('app/assets/notification.svg', 'app/assets'), ('app/assets/app.ico', 'app/assets')],
    hiddenimports=entry_modules + ['keyring.backends.Windows'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='YMusicPlaylistManager',
    icon='app/assets/app.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='YMusicPlaylistManager')
