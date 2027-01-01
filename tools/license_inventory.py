"""Сбор метаданных и прилагаемых лицензий установленных зависимостей."""

import json
import re
import shutil
from collections import deque
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from packaging.requirements import Requirement


ROOTS = ('PySide6', 'yandex-music', 'mutagen', 'keyring', 'requests', 'pyinstaller', 'pytest')


def build_inventory(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    pending = deque((name, frozenset()) for name in ROOTS)
    seen = set()
    processed = set()
    entries = []
    while pending:
        requested, extras = pending.popleft()
        try:
            package = distribution(requested)
        except PackageNotFoundError as exc:
            if requested == 'pytest':
                entries.append({'name': requested, 'missing': True, 'files': []})
                continue
            raise RuntimeError(f'Зависимость не установлена: {requested}') from exc
        name = package.metadata['Name']
        key = re.sub(r'[-_.]+', '-', name).lower()
        state = (key, extras)
        if state in processed:
            continue
        processed.add(state)
        classifiers = [c for c in package.metadata.get_all('Classifier', []) if c.startswith('License ::')]
        record = {'name': name, 'version': package.version,
                  'license_expression': package.metadata.get('License-Expression'),
                  'license': package.metadata.get('License'),
                  'license_classifiers': classifiers, 'files': []}
        for item in (package.files or []) if key not in seen else []:
            parts = [part.lower() for part in item.parts]
            filename = item.name.lower()
            if not (filename.startswith(('license', 'licence', 'copying', 'notice')) or 'licenses' in parts):
                continue
            source = Path(package.locate_file(item))
            if not source.is_file():
                continue
            folder = destination / f'{key}-{package.version}'
            folder.mkdir(exist_ok=True)
            target = folder / f'{len(record["files"]):03d}-{item.name}'
            shutil.copyfile(source, target)
            record['files'].append(str(target.relative_to(destination)).replace('\\', '/'))
        if key not in seen:
            entries.append(record)
            seen.add(key)
        for value in package.requires or []:
            requirement = Requirement(value)
            if requirement.marker is None or any(requirement.marker.evaluate({'extra': extra}) for extra in extras | {''}):
                pending.append((requirement.name, frozenset(requirement.extras)))
    entries.sort(key=lambda item: item['name'].lower())
    (destination / 'inventory.json').write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
    return entries


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Собрать сведения о лицензиях зависимостей.')
    parser.add_argument('destination')
    args = parser.parse_args()
    items = build_inventory(args.destination)
    print(f'Обработано пакетов: {len(items)}; проверьте inventory.json и приложенные тексты.')
