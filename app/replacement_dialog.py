"""Выбор и привязка локального MP3 к треку коллекции."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from app.local_replacements import load_replacements, save_replacement
from app.version_dialog import VersionDialog


class ReplacementDialog(QDialog):
    def __init__(self, parent, account, collection_title, tracks):
        super().__init__(parent)
        self.account = account
        self.track_details = tracks
        self.replacements = load_replacements(account)
        self.setWindowTitle(f'Версии треков · {collection_title}')
        self.resize(760, 500)
        layout = QVBoxLayout(self)
        hint = QLabel('Выберите трек, чтобы найти его версии или привязать локальный MP3 для следующих синхронизаций.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        search = QLineEdit()
        search.setPlaceholderText('Поиск по названию, исполнителю или ID')
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self.filter_tracks)
        layout.addWidget(search)
        self.tracks = QTreeWidget()
        self.tracks.setRootIsDecorated(False)
        self.tracks.setHeaderLabels(['Трек', 'Локальный MP3'])
        self.tracks.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.tracks)
        for track_id, (title, artist) in tracks.items():
            saved = self.replacements.get(track_id)
            title = title or f'Трек {track_id}'
            label = f'{artist} — {title}' if artist else title
            row = QTreeWidgetItem([label, saved.filename if saved else ''])
            row.setData(0, Qt.ItemDataRole.UserRole, track_id)
            row.setToolTip(0, f'ID: {track_id}')
            self.tracks.addTopLevelItem(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.find = QPushButton('Найти версию…')
        self.find.clicked.connect(self.find_version)
        self.choose = QPushButton('Подставить свой файл…')
        self.choose.clicked.connect(self.choose_file)
        self.tracks.currentItemChanged.connect(self.update_actions)
        actions.addWidget(self.find)
        actions.addWidget(self.choose)
        actions.addStretch()
        close = QPushButton('Готово')
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.update_actions()

    def filter_tracks(self, text):
        query = text.strip().casefold()
        for index in range(self.tracks.topLevelItemCount()):
            row = self.tracks.topLevelItem(index)
            row.setHidden(query not in f'{row.text(0)} {row.data(0, Qt.ItemDataRole.UserRole)}'.casefold())
        self.update_actions()

    def update_actions(self, *_):
        row = self.tracks.currentItem()
        enabled = row is not None and not row.isHidden()
        self.find.setEnabled(enabled)
        self.choose.setEnabled(enabled)

    def find_version(self):
        row = self.tracks.currentItem()
        if row is not None and not row.isHidden():
            title, artist = self.track_details[row.data(0, Qt.ItemDataRole.UserRole)]
            VersionDialog(self, title, artist).exec()

    def choose_file(self):
        row = self.tracks.currentItem()
        if row is None or row.isHidden():
            return
        source, _ = QFileDialog.getOpenFileName(self, 'Выберите локальный MP3', '', 'Аудио MP3 (*.mp3)')
        if not source:
            return
        track_id = row.data(0, Qt.ItemDataRole.UserRole)
        try:
            replacement = save_replacement(self.account, track_id, source)
        except (ValueError, RuntimeError, OSError) as exc:
            QMessageBox.warning(self, 'Локальный MP3', f'Не удалось сохранить замену. {exc}')
            return
        row.setText(1, replacement.filename)
        self.status.setText('Замена сохранена. Запустите синхронизацию, чтобы записать её в папку.')
