from app.files import safe_name


def test_transliteration_and_forbidden_characters():
    assert safe_name('ДДТ - Что такое осень?') == 'DDT - Chto takoe osen'


def test_reserved_and_empty_names():
    assert safe_name('CON') == '_CON'
    assert safe_name('***') == 'Unknown'
