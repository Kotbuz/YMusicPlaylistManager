"""Просмотр версий трека из каталога iTunes."""

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QDialog, QFormLayout, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from app.version_search import parse_versions, search_url


class VersionDialog(QDialog):
    def __init__(self, parent, title, artist):
        super().__init__(parent)
        self.setWindowTitle('Найти версию')
        self.resize(820, 460)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit(title)
        self.artist = QLineEdit(artist)
        form.addRow('Название', self.title)
        form.addRow('Исполнитель', self.artist)
        layout.addLayout(form)
        self.results = QTreeWidget()
        self.results.setRootIsDecorated(False)
        self.results.setHeaderLabels(['Название', 'Исполнитель', 'Альбом', 'Длительность', 'Отметка'])
        for column in range(3):
            self.results.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column in (3, 4):
            self.results.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.results.header().setStretchLastSection(False)
        layout.addWidget(self.results)
        self.status = QLabel('Источник: каталог iTunes (США).')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.search_button = QPushButton('Найти')
        self.search_button.setDefault(True)
        self.search_button.clicked.connect(self.search)
        buttons.addWidget(self.search_button)
        buttons.addStretch()
        close = QPushButton('Закрыть')
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.finished.connect(self.stop_request)
        self.title.textChanged.connect(self.update_button)
        self.update_button()

    def update_button(self):
        self.search_button.setEnabled(bool(self.title.text().strip()) and self.reply is None)

    def search(self):
        if self.reply is not None or not self.title.text().strip():
            return
        title, artist = self.title.text(), self.artist.text()
        self.results.clear()
        self.status.setText('Ищем варианты в каталоге iTunes…')
        request = QNetworkRequest(QUrl(search_url(title, artist)))
        request.setTransferTimeout(12000)
        self.reply = self.network.get(request)
        self.reply.finished.connect(lambda: self.show_results(title, artist))
        self.update_button()

    def stop_request(self):
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()

    def show_results(self, title, artist):
        reply, self.reply = self.reply, None
        if reply is None:
            return
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.status.setText('Не удалось получить ответ от iTunes. Попробуйте позже.')
                return
            try:
                versions = parse_versions(bytes(reply.readAll()), title, artist)
            except ValueError:
                self.status.setText('Каталог вернул ответ неожиданного формата.')
                return
            for version in versions:
                self.results.addTopLevelItem(QTreeWidgetItem(
                    [version.title, version.artist, version.album, version.duration, version.rating]))
            if versions:
                self.status.setText(f'Вариантов в каталоге iTunes (США): {len(versions)}.')
            else:
                self.status.setText('В каталоге iTunes (США) ничего не найдено. Уточните название или исполнителя.')
        finally:
            reply.deleteLater()
            self.update_button()
