"""Безопасное формирование имён файлов для Windows."""

import re
import unicodedata

_CYRILLIC = dict(zip(
    'абвгдеёжзийклмнопрстуфхцчшщъыьэюя',
    ('a', 'b', 'v', 'g', 'd', 'e', 'e', 'zh', 'z', 'i', 'y', 'k', 'l', 'm',
     'n', 'o', 'p', 'r', 's', 't', 'u', 'f', 'h', 'ts', 'ch', 'sh', 'sch',
     '', 'y', '', 'e', 'yu', 'ya'),
))
_RESERVED = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', re.I)


def safe_name(value: str, fallback: str = 'Unknown', limit: int = 100) -> str:
    parts = []
    for char in str(value or ''):
        lower = char.lower()
        if lower in _CYRILLIC:
            replacement = _CYRILLIC[lower]
            parts.append(replacement.capitalize() if char.isupper() else replacement)
        else:
            parts.append(char)
    text = unicodedata.normalize('NFKD', ''.join(parts)).encode('ascii', 'ignore').decode()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip(' .')[:limit].rstrip(' .') or fallback
    return '_' + text if _RESERVED.match(text) else text
