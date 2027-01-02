"""Настройки обновлений и фоновые запросы к GitHub."""

import os
import subprocess
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout

from app.settings import save_auto_update_check
from app.updates import check_latest, current_version, download_installer


class UpdatePanel(QGroupBox):
    new_version = Signal(str)

    def __init__(self, window):
        super().__init__('Обновления')
        self.window = window
        self.version = current_version()
        self.release = None
        self.announced = None
        self.operation = None
        self.installer = None
        self.messages = SimpleQueue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.setInterval(100)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'Текущая версия: {self.version}'))
        self.automatic = QCheckBox('Проверять обновления при запуске')
        self.automatic.setChecked(True)
        self.automatic.toggled.connect(self.save_preference)
        layout.addWidget(self.automatic)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.notes = QTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(120)
        self.notes.hide()
        layout.addWidget(self.notes)
        buttons = QHBoxLayout()
        self.check_button = QPushButton('Проверить обновления')
        self.check_button.clicked.connect(self.check)
        self.install_button = QPushButton('Обновить')
        self.install_button.clicked.connect(self.install)
        self.install_button.hide()
        buttons.addWidget(self.check_button)
        buttons.addWidget(self.install_button)
        buttons.addStretch()
        layout.addLayout(buttons)

    def configure(self, enabled):
        self.automatic.blockSignals(True)
        self.automatic.setChecked(enabled)
        self.automatic.blockSignals(False)
        if enabled and self.version != '0.0.0':
            QTimer.singleShot(0, self.check_on_startup)

    def check_on_startup(self):
        if self.automatic.isChecked():
            self.check()

    def save_preference(self, enabled):
        try:
            save_auto_update_check(enabled)
        except (OSError, RuntimeError, ValueError):
            self.automatic.blockSignals(True)
            self.automatic.setChecked(not enabled)
            self.automatic.blockSignals(False)
            self.status.setText('Не удалось сохранить настройку проверки обновлений.')

    def run(self, operation, task):
        self.operation = operation
        self.check_button.setEnabled(False)
        self.install_button.setEnabled(False)
        messages = self.messages

        def work():
            try:
                messages.put(('result', task()))
            except Exception as exc:
                messages.put(('error', str(exc)))

        Thread(target=work, daemon=True).start()
        self.timer.start()

    def check(self):
        if self.operation is not None:
            return
        self.discard_installer()
        self.release = None
        self.install_button.hide()
        self.notes.hide()
        self.status.setText('Проверяем обновления…')
        version = self.version
        self.run('check', lambda: check_latest(version))

    def install(self):
        if self.operation is not None:
            return
        if self.window.thread is not None or self.window.auth_thread is not None:
            self.status.setText('Дождитесь окончания текущей операции перед обновлением.')
            return
        if self.installer is not None:
            self.launch()
            return
        release = self.release
        if release is None or release.size is None:
            return
        self.status.setText('Скачиваем установщик…')
        messages = self.messages
        last_percent = -1

        def progress(percent):
            nonlocal last_percent
            if percent != last_percent:
                last_percent = percent
                messages.put(('progress', percent))

        self.run('download', lambda: download_installer(release, progress))

    def poll(self):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except Empty:
                return
            if kind == 'progress':
                self.status.setText(f'Скачиваем установщик… {value} %')
                continue
            operation = self.operation
            self.timer.stop()
            self.operation = None
            self.check_button.setEnabled(True)
            self.install_button.setEnabled(True)
            if kind == 'error':
                prefix = 'Не удалось проверить версию' if operation == 'check' else 'Не удалось скачать обновление'
                self.status.setText(f'{prefix}. {value}')
            elif operation == 'check':
                self.show_release(value)
            else:
                self.installer = value
                self.launch()
            return

    def show_release(self, release):
        self.release = release
        if release is None:
            self.status.setText('Новых версий нет.')
            return
        message = f'Доступна новая версия {release.version}.'
        if release.size is None:
            message += ' В релизе отсутствует установщик или контрольная сумма.'
        self.status.setText(message)
        if release.notes:
            self.notes.setPlainText(release.notes)
            self.notes.show()
        self.install_button.setVisible(release.size is not None)
        if release.version != self.announced:
            self.announced = release.version
            self.new_version.emit(message)

    def launch(self):
        if self.window.thread is not None or self.window.auth_thread is not None:
            self.status.setText('Установщик готов. Когда операция закончится, снова нажмите «Обновить».')
            return
        try:
            subprocess.Popen([str(self.installer)], env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})
        except OSError as exc:
            self.status.setText(f'Не удалось запустить установщик. {exc}')
            return
        self.installer = None
        self.window.close()

    def discard_installer(self):
        if self.installer is not None:
            try:
                self.installer.unlink(missing_ok=True)
                self.installer.parent.rmdir()
            except OSError:
                pass
            self.installer = None
