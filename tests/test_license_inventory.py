"""Проверки сбора лицензий без обращения к сети."""

import json
from email.message import Message
from pathlib import PurePosixPath
from types import SimpleNamespace

from tools import license_inventory


def test_inventory_collects_dependencies_and_license_texts(tmp_path, monkeypatch):
    packages = {}
    for name in ('root', 'child'):
        directory = tmp_path / name
        (directory / 'licenses').mkdir(parents=True)
        (directory / 'licenses' / 'LICENSE').write_text(f'{name} license', encoding='utf-8')
        metadata = Message()
        metadata['Name'] = name
        metadata['License-Expression'] = 'MIT'
        packages[name] = SimpleNamespace(metadata=metadata, version='1.0',
            files=[PurePosixPath('licenses/LICENSE')],
            requires=['child', 'optional; extra == "feature"'] if name == 'root' else [],
            locate_file=lambda item, folder=directory: folder / str(item))
    monkeypatch.setattr(license_inventory, 'ROOTS', ('root',))
    monkeypatch.setattr(license_inventory, 'distribution', lambda name: packages[name])
    target = tmp_path / 'output'
    result = license_inventory.build_inventory(target)
    assert [item['name'] for item in result] == ['child', 'root']
    assert json.loads((target / 'inventory.json').read_text(encoding='utf-8')) == result
    assert (target / result[0]['files'][0]).read_text(encoding='utf-8') == 'child license'


def test_inventory_follows_explicit_dependency_extras(tmp_path, monkeypatch):
    packages = {}
    for name in ('root', 'child', 'optional'):
        metadata = Message()
        metadata['Name'] = name
        packages[name] = SimpleNamespace(metadata=metadata, version='1.0', files=[],
            requires={'root': ['child[feature]'], 'child': ['optional; extra == "feature"']}.get(name, []))
    monkeypatch.setattr(license_inventory, 'ROOTS', ('root',))
    monkeypatch.setattr(license_inventory, 'distribution', lambda name: packages[name])
    result = license_inventory.build_inventory(tmp_path / 'output')
    assert [item['name'] for item in result] == ['child', 'optional', 'root']
