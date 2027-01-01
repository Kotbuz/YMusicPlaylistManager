import json

import pytest

from app.settings import load_parallelism, load_settings, save_directory, save_parallelism, settings_path


def test_directory_is_persisted_without_token(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    save_directory('E:\\Music')
    assert load_settings()['directory'] == 'E:\\Music'
    assert json.loads(settings_path().read_text(encoding='utf-8')) == {'directory': 'E:\\Music'}


def test_corrupt_settings_are_not_silently_overwritten(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    settings_path().parent.mkdir(parents=True)
    settings_path().write_text('{', encoding='utf-8')
    with pytest.raises(json.JSONDecodeError):
        save_directory('E:\\Music')
    assert settings_path().read_text(encoding='utf-8') == '{'


def test_parallelism_defaults_to_three_and_persists(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert load_parallelism() == 3
    save_parallelism(5)
    save_directory('M:\\Music')
    assert load_parallelism() == 5
    assert load_settings()['directory'] == 'M:\\Music'
    with pytest.raises(ValueError):
        save_parallelism(9)
    assert load_parallelism() == 5
