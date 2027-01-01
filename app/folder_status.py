"""Проверка локальных папок без изменения файлов."""

from pathlib import Path

from app.sync import location, read_index


def inspect_destination(client, playlists, root):
    root = Path(root) if root else None
    if root is None or not root.is_dir():
        return ['Не удалось проверить'] * len(playlists), [], 'Выберите доступную папку назначения.'
    try:
        folders = list(root.iterdir())
        expected = [location(client, playlist, root)[1] for playlist in playlists]
        expected_names = {folder.name.casefold() for folder in expected}
        status = []
        for folder in expected:
            if folder.is_symlink():
                status.append('Не удалось проверить')
            elif not folder.exists():
                status.append('Ещё не сохранён')
            elif not folder.is_dir() or not (folder / '.ympm-index.json').is_file():
                status.append('Не удалось проверить')
            else:
                try:
                    read_index(folder)
                    status.append('Есть в папке')
                except (OSError, ValueError, TypeError, KeyError):
                    status.append('Не удалось проверить')
        local = []
        for folder in folders:
            if folder.name.casefold() in expected_names or folder.is_symlink() or not folder.is_dir():
                continue
            if not (folder / '.ympm-index.json').is_file():
                continue
            try:
                read_index(folder)
                local.append(folder.name)
            except (OSError, ValueError, TypeError, KeyError):
                local.append(folder.name + ' — индекс недоступен')
        return status, sorted(local, key=str.casefold), ''
    except (OSError, ValueError, TypeError, AttributeError):
        return ['Не удалось проверить'] * len(playlists), [], 'Не удалось прочитать папку назначения.'
