"""Русский перевод стандартных кнопок и диалогов Qt."""

from PySide6.QtCore import QLibraryInfo, QTranslator


def install_russian(app):
    translator = QTranslator(app)
    directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not translator.load('qtbase_ru', directory):
        raise RuntimeError('Не найден перевод стандартных диалогов Qt.')
    app.installTranslator(translator)
    return translator
