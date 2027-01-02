"""Оконный прототип просмотра и сохранения выбранного плейлиста."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QHeaderView, QStackedWidget, QTabWidget, QTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from app.auth import AuthError, VERIFY_URL, authenticate
from app.collections import Collection, fetch_collection
from app.control import OperationCancelled, check_cancel
from app.diagnostics import describe_saved, diagnose
from app.folder_status import inspect_destination
from app.notification_popup import NotificationPopup
from app.notification_icon import notification_icon
from app.progress_panel import ProgressPanel
from app.library import load_library
from app.localization import install_russian
from app.local_replacements import load_replacements
from app.replacement_dialog import ReplacementDialog
from app.settings import delete_token, load_parallelism, load_settings, load_token, save_directory, save_parallelism, save_token
from app.shuffle import apply_shuffle, build_shuffle_plan
from app.sync import apply_deletions, build_plan, establish_baselines, location
from app.theme import STYLESHEET
from app.update_panel import UpdatePanel
from app.volume import volume_identity
from app.verification import format_verification, verify_collection, verify_local_folder
from app.work_state import WorkStore, describe_collection, resolve_collection
from app.download import save_playlist


class Worker(QObject):
    done = Signal(object)
    error = Signal(str)
    progress = Signal(str)
    progress_count = Signal(int, int, str)
    transfer = Signal(object)

    def __init__(self, action):
        super().__init__()
        self.action = action

    def run(self):
        try:
            self.done.emit(self.action(self.progress.emit))
        except Exception as exc:
            self.error.emit(f'{type(exc).__name__}: {exc}')


class AuthWorker(QObject):
    code = Signal(str, str)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, cancel):
        super().__init__()
        self.cancel = cancel

    def run(self):
        try:
            token = authenticate(self.code.emit, self.cancel)
            if self.cancel.is_set():
                return
            from yandex_music import Client
            Client(token).init()
            if not self.cancel.is_set():
                self.done.emit(token)
        except AuthError as exc:
            self.error.emit(str(exc))
        except Exception:
            self.error.emit('Не удалось проверить доступ к аккаунту. Попробуйте ещё раз.')
        finally:
            self.finished.emit()

    finished = Signal()


def load_playlists(token, report):
    from yandex_music import Client
    report('Подключение к аккаунту…')
    client = Client(token).init()
    playlists = client.users_playlists_list()
    if playlists is None:
        raise ValueError('Не удалось получить собственные плейлисты.')
    return client, list(playlists), load_library(client, report)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.client = None
        self.playlists = []
        self.thread = None
        self.auth_thread = None
        self.cancel_event = None
        self.retry_batches = []
        self.work_store = None
        self.resume_prompted = False
        self.setWindowTitle('YMusic Playlist Manager')
        self.setWindowIcon(QIcon(str(Path(__file__).parent / 'assets' / 'app.ico')))
        self.resize(1200, 800)
        self.setMinimumSize(820, 600)
        box = QVBoxLayout()
        box.setContentsMargins(28, 22, 28, 22)
        box.setSpacing(14)
        header = QHBoxLayout()
        brand = QVBoxLayout()
        title = QLabel('ВАША МУЗЫКА')
        title.setObjectName('brand')
        brand.addWidget(title)
        header.addLayout(brand)
        header.addStretch()
        self.connect_button = QPushButton('Обновить коллекцию')
        self.connect_button.clicked.connect(self.connect_account)
        header.addWidget(self.connect_button)
        self.settings_button = QPushButton('Настройки')
        self.settings_button.clicked.connect(self.show_settings)
        self.notify_button = QPushButton()
        self.notify_button.setObjectName('notificationButton')
        self.notify_button.setFixedSize(44, 44)
        self.notify_button.setIconSize(QSize(24, 24))
        self.notify_button.setAccessibleName('Уведомления')
        self.notify_icon_idle = notification_icon('#929b8f')
        self.notify_icon_unread = notification_icon('#c5f43b')
        self.notify_button.setIcon(self.notify_icon_idle)
        self.notify_button.setToolTip('Уведомления')
        self.notify_button.clicked.connect(self.show_notifications)
        header.addWidget(self.notify_button)
        box.addLayout(header)

        body = QHBoxLayout()
        box.addLayout(body, 1)
        menu = QVBoxLayout()
        body.addLayout(menu)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        self.nav_buttons = []
        for name in ('Медиатека', 'Обзор коллекции', 'Только в папке', 'Настройки'):
            button = self.settings_button if name == 'Настройки' else QPushButton(name)
            if button is self.settings_button:
                menu.addStretch()
            else:
                index = len(self.nav_buttons)
                button.clicked.connect(lambda checked=False, i=index: self.open_page(i))
            button.setCheckable(True)
            button.setObjectName('navigation')
            self.nav_buttons.append(button)
            menu.addWidget(button)
        self.settings_page = QWidget()
        settings_layout = QVBoxLayout(self.settings_page)
        settings_title = QLabel('Настройки')
        settings_title.setObjectName('heading')
        settings_layout.addWidget(settings_title)
        account = QGroupBox('АККАУНТ')
        account_box = QVBoxLayout(account)
        account_row = QHBoxLayout()
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText('Токен Яндекс Музыки')
        account_row.addWidget(self.token, 1)
        self.auth_button = QPushButton('Войти через Яндекс ID')
        self.auth_button.clicked.connect(self.begin_authorization)
        self.account_status = QLabel('Вход не выполнен')
        account_box.addWidget(self.account_status)
        self.settings_connect_button = QPushButton('Загрузить коллекцию')
        self.settings_connect_button.clicked.connect(self.connect_account)
        manual = QPushButton('Ввести токен вручную')
        manual.setCheckable(True)
        manual.toggled.connect(self.token.setVisible)
        self.token.hide()
        account_box.addWidget(manual)
        account_box.addLayout(account_row)
        account_actions = QHBoxLayout()
        account_actions.addWidget(self.auth_button, 1)
        account_actions.addWidget(self.settings_connect_button, 1)
        account_box.addLayout(account_actions)
        account_options = QHBoxLayout()
        self.remember = QCheckBox('Запомнить токен в хранилище Windows')
        account_options.addWidget(self.remember)
        account_box.addLayout(account_options)
        forget = QPushButton('Удалить сохранённый токен')
        forget.clicked.connect(self.forget_token)
        forget.setObjectName('subtle')
        account_box.addWidget(forget, 0, Qt.AlignmentFlag.AlignLeft)
        settings_layout.addWidget(account)

        path_row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText('Выберите папку или флешку')
        self.path.editingFinished.connect(self.refresh_folder_status)
        path_row.addWidget(self.path, 1)
        choose = QPushButton('Обзор…')
        choose.clicked.connect(self.choose_folder)
        path_row.addWidget(choose)
        destination = QGroupBox('Папка для музыки')
        destination_box = QVBoxLayout(destination)
        destination_box.addLayout(path_row)
        settings_layout.addWidget(destination)
        parallel_row = QHBoxLayout()
        parallel_row.addWidget(QLabel('Одновременно загружать треков:'))
        self.parallelism = QSpinBox()
        self.parallelism.setRange(1, 8)
        self.parallelism.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.parallelism.setFixedWidth(55)
        try:
            self.parallelism.setValue(load_parallelism())
        except Exception:
            self.parallelism.setValue(3)
        self.parallelism.valueChanged.connect(self.update_parallelism)
        decrease = QPushButton('−')
        decrease.setObjectName('stepButton')
        decrease.setFixedSize(40, 40)
        decrease.setAccessibleName('Уменьшить число загрузок')
        decrease.clicked.connect(self.parallelism.stepDown)
        increase = QPushButton('+')
        increase.setObjectName('stepButton')
        increase.setFixedSize(40, 40)
        increase.setAccessibleName('Увеличить число загрузок')
        increase.clicked.connect(self.parallelism.stepUp)
        parallel_row.addWidget(decrease)
        parallel_row.addWidget(self.parallelism)
        parallel_row.addWidget(increase)
        parallel_row.addStretch()
        downloads = QGroupBox('Загрузка')
        download_options = QVBoxLayout(downloads)
        download_options.addLayout(parallel_row)
        limit_hint = QLabel('При частых ограничениях сервиса уменьшите число одновременных загрузок.')
        limit_hint.setWordWrap(True)
        download_options.addWidget(limit_hint)
        settings_layout.addWidget(downloads)
        self.updates = UpdatePanel(self)
        self.updates.new_version.connect(self.add_event)
        settings_layout.addWidget(self.updates)
        settings_layout.addStretch()
        self.destination_summary = QLabel('Папка назначения не выбрана')
        self.destination_summary.setWordWrap(True)
        self.destination_summary.setObjectName('muted')
        self.path.textChanged.connect(self.update_destination_summary)
        destination_box.addWidget(self.destination_summary)

        left = QWidget()
        left_box = QVBoxLayout(left)
        heading = QLabel('Медиатека')
        heading.setObjectName('heading')
        left_box.addWidget(heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Поиск по названию')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_playlists)
        left_box.addWidget(self.search)
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(['Название', 'На носителе'])
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        left_box.addWidget(self.list)
        self.pages.addWidget(left)

        self.library = QTreeWidget()
        self.library.setHeaderLabel('Обзор коллекции')
        self.library.itemDoubleClicked.connect(self.select_library_item)
        self.pages.addWidget(self.library)
        local_page = QWidget()
        local_box = QVBoxLayout(local_page)
        local_hint = QLabel('Папки с индексом приложения, не сопоставленные с загруженными плейлистами. Это не означает, что они удалены из Яндекс Музыки.')
        local_hint.setObjectName('muted')
        local_hint.setWordWrap(True)
        local_box.addWidget(local_hint)
        self.local_list = QListWidget()
        local_box.addWidget(self.local_list)
        self.pages.addWidget(local_page)
        settings_scroll = QScrollArea()
        settings_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setWidget(self.settings_page)
        self.pages.addWidget(settings_scroll)
        self.open_page(0)

        actions = QHBoxLayout()
        self.save_button = QPushButton('Сохранить выбранные')
        self.save_button.setObjectName('primary')
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button, 1)
        self.shuffle_button = QPushButton('Перемешать имена')
        self.shuffle_button.clicked.connect(self.shuffle)
        actions.addWidget(self.shuffle_button, 1)
        self.verify_button = QPushButton('Проверить синхронизацию')
        self.verify_button.setToolTip('Проверить выбранные коллекции или все папки с индексом, если ничего не выбрано.')
        self.verify_button.clicked.connect(self.verify_selected)
        actions.addWidget(self.verify_button, 1)
        left_box.addLayout(actions)
        self.replacement_button = QPushButton('Версии треков…')
        self.replacement_button.setToolTip('Найти версию трека или подставить локальный MP3.')
        self.replacement_button.clicked.connect(self.choose_replacement)
        left_box.addWidget(self.replacement_button, alignment=Qt.AlignmentFlag.AlignLeft)
        jobs = QHBoxLayout()
        self.retry_button = QPushButton('Повторить ошибки')
        self.retry_button.setEnabled(False)
        self.retry_button.clicked.connect(lambda: self.notifications.hide())
        self.retry_button.clicked.connect(self.retry_failed)

        self.resume_button = QPushButton('Продолжить загрузку')
        self.resume_button.setEnabled(False)
        self.resume_button.clicked.connect(lambda: self.notifications.hide())
        self.resume_button.clicked.connect(self.resume_job)

        self.progress_button = QPushButton('Подробнее')
        self.progress_button.clicked.connect(self.show_progress_panel)
        jobs.addWidget(self.progress_button, 1)
        self.cancel_button = QPushButton('Остановить')
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_download)
        jobs.addWidget(self.cancel_button, 1)

        self.status = QLabel('Готово к работе')
        self.status.setObjectName('status')
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        box.addWidget(self.status)
        self.progress_label = QLabel('')
        self.progress_label.setObjectName('muted')
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFormat('%p%')
        self.progress_label.hide()
        self.progress_bar.hide()
        self.speed = QLabel('0 КБ/с')
        self.progress_bar.setMaximumWidth(110)
        jobs.insertWidget(0, self.progress_label, 1)
        jobs.insertWidget(1, self.progress_bar)
        jobs.insertWidget(2, self.speed)
        box.addLayout(jobs)
        self.progress_panel = ProgressPanel(self)
        self.progress_panel.speed_changed.connect(self.speed.setText)
        self.progress_panel.cancel_requested.connect(self.cancel_download)

        self.notifications = NotificationPopup(self)
        notifications_layout = QVBoxLayout(self.notifications)
        notifications_layout.setContentsMargins(14, 23, 14, 14)
        self.notification_tabs = QTabWidget()
        notifications_layout.addWidget(self.notification_tabs)
        events = QWidget()
        events_box = QVBoxLayout(events)
        self.events = QTreeWidget()
        self.events.setHeaderHidden(True)
        self.events.setWordWrap(True)
        events_box.addWidget(self.events)
        self.event_group = None
        self.forget_job_button = QPushButton('Забыть прерванную загрузку')
        self.forget_job_button.clicked.connect(self.forget_job)
        events_box.addWidget(self.resume_button)
        events_box.addWidget(self.forget_job_button)
        self.notification_tabs.addTab(events, 'События')
        errors = QWidget()
        errors_box = QVBoxLayout(errors)
        self.error_details = QTextEdit()
        self.error_details.setReadOnly(True)
        errors_box.addWidget(self.error_details)
        errors_box.addWidget(self.retry_button)
        self.errors_button = QPushButton('Очистить сохранённые ошибки')
        self.errors_button.clicked.connect(self.clear_saved_errors)
        errors_box.addWidget(self.errors_button)
        self.notification_tabs.addTab(errors, 'Ошибки')
        self.notification_count = 0
        widget = QWidget()
        widget.setLayout(box)
        self.setCentralWidget(widget)
        try:
            self.work_store = WorkStore()
        except Exception as exc:
            self.add_event(f'Не удалось прочитать состояние загрузок: {type(exc).__name__}. Сохранение заданий недоступно.')
        try:
            settings = load_settings()
            self.path.setText(settings.get('directory', ''))
            self.updates.configure(settings.get('auto_update_check') is not False)
        except Exception as exc:
            self.add_event(f'Не удалось прочитать настройки: {exc}')
        try:
            token = load_token()
            if token:
                self.token.setText(token)
                self.remember.setChecked(True)
        except Exception as exc:
            self.add_event(f'Не удалось прочитать сохранённый токен: {type(exc).__name__}')
        self.refresh_folder_status()
        self.refresh_work_state()
        if self.token.text().strip():
            # Запускаем после создания окна, чтобы статус загрузки был виден.
            QTimer.singleShot(0, self.connect_account)

    def start(self, action, callback, cancellable=False):
        if self.thread is not None:
            return
        self.connect_button.setEnabled(False)
        self.settings_connect_button.setEnabled(False)
        self.auth_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.shuffle_button.setEnabled(False)
        self.verify_button.setEnabled(False)
        self.replacement_button.setEnabled(False)
        self.retry_button.setEnabled(False)
        self.resume_button.setEnabled(False)
        self.errors_button.setEnabled(False)
        self.forget_job_button.setEnabled(False)
        self.cancel_event = threading.Event() if cancellable else None
        self.cancel_button.setEnabled(cancellable)
        self.thread = QThread()
        self.worker = Worker(action)
        self._result = None
        self._has_result = False
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        if callback == self.completed_save:
            self.event_group = QTreeWidgetItem(['Обработка выбранных коллекций'])
            self.events.insertTopLevelItem(0, self.event_group)
            self.worker.progress.connect(self.append_operation_detail)
        else:
            self.worker.progress.connect(self.add_event)
        self.worker.progress_count.connect(self.update_progress)
        self.worker.transfer.connect(self.progress_panel.update_track)
        def capture(result):
            self._result = result
            self._has_result = True
        self.worker.done.connect(capture)
        self.worker.error.connect(self.worker_failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.error.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.finished)
        self.thread.finished.connect(lambda: callback(self._result) if self._has_result else None)
        self.thread.start()

    def worker_failed(self, message):
        if self.event_group is not None:
            self.event_group.setText(0, 'Ошибка: ' + message)
            self.event_group = None
            self.mark_notification(message)
        else:
            self.add_event('Ошибка: ' + message)

    def finished(self):
        self.thread.deleteLater()
        self.thread = None
        self.connect_button.setEnabled(True)
        self.settings_connect_button.setEnabled(True)
        self.auth_button.setEnabled(True)
        self.save_button.setEnabled(True)
        self.shuffle_button.setEnabled(True)
        self.verify_button.setEnabled(True)
        self.replacement_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText('Остановить')
        self.progress_panel.finish()
        self.refresh_work_state()
        self.refresh_folder_status()

    def cancel_download(self):
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.progress_panel.cancel_button.setEnabled(False)
            self.status.setText('Отмена запрошена. Ожидание завершения текущей операции…')

    def show_settings(self):
        self.open_page(3)

    def open_page(self, index):
        self.pages.setCurrentIndex(index)
        for i, button in enumerate(self.nav_buttons):
            button.setChecked(i == index)

    def filter_playlists(self):
        query = self.search.text().strip().casefold()
        for row in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(row)
            item.setHidden(query not in item.text(0).casefold())

    def update_destination_summary(self, text):
        if text.strip():
            available = Path(text).is_dir()
            self.destination_summary.setText(f'{text} · ' + ('Папка доступна' if available else 'Папка недоступна'))
        else:
            self.destination_summary.setText('Папка назначения не выбрана')
        self.destination_summary.setToolTip(text)

    def update_parallelism(self, value):
        try:
            save_parallelism(value)
        except Exception as exc:
            self.add_event(f'Не удалось сохранить число потоков: {type(exc).__name__}')

    def refresh_work_state(self):
        self.retry_batches = []
        if self.work_store is None:
            self.retry_button.setEnabled(False)
            self.resume_button.setEnabled(False)
            self.errors_button.setEnabled(False)
            self.forget_job_button.setEnabled(False)
            return
        try:
            state = self.work_store.snapshot()
            count = sum(len(batch['tracks']) for batch in state['errors'])
            self.notification_tabs.setTabText(1, f'Ошибки ({count})' if count else 'Ошибки')
            lines = []
            for batch in state['errors']:
                lines.append(f'{batch["collection"].get("title", "Коллекция")} · {batch["root"]}')
                lines.extend(f'Трек {key}: {describe_saved(reason)}' for key, reason in batch['tracks'].items())
            self.error_details.setPlainText('\n'.join(lines) if lines else 'Сохранённых ошибок нет.')
            self.errors_button.setEnabled(bool(count))
            self.forget_job_button.setEnabled(state['active'] is not None)
            self.resume_button.setEnabled(state['active'] is not None and self.client is not None)
            if self.client is not None:
                for batch in state['errors']:
                    collection = resolve_collection(self.client, self.playlists, batch['collection'])
                    if collection is not None:
                        self.retry_batches.append({'playlist': collection, 'root': batch['root'],
                                                   'snapshot': batch['snapshot'], 'keys': set(batch['tracks']),
                                                   'volume': batch.get('volume'),
                                                   'account': self.client.me.account.uid})
            self.retry_button.setEnabled(bool(self.retry_batches))
        except Exception as exc:
            self.retry_button.setEnabled(False)
            self.resume_button.setEnabled(False)
            self.add_event(f'Не удалось прочитать состояние загрузок: {type(exc).__name__}.')

    def clear_saved_errors(self):
        if self.work_store is None:
            return
        answer = QMessageBox.question(self, 'Очистить ошибки', 'Удалить весь сохранённый список ошибок?')
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.work_store.clear_errors()
                self.refresh_work_state()
            except Exception as exc:
                QMessageBox.warning(self, 'Ошибка', f'Не удалось очистить список: {type(exc).__name__}')

    def forget_job(self):
        if self.work_store is None:
            return
        answer = QMessageBox.question(self, 'Забыть загрузку',
                                      'Удалить запись о прерванной загрузке? Сохранённые файлы и ошибки останутся.')
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.work_store.finish_active()
                self.refresh_work_state()
            except Exception as exc:
                QMessageBox.warning(self, 'Ошибка', f'Не удалось обновить состояние: {type(exc).__name__}')

    def offer_resume(self):
        if self.thread is not None or self.client is None or self.work_store is None:
            return
        active = self.work_store.snapshot()['active']
        if active is None:
            return
        answer = QMessageBox.question(self, 'Прерванная загрузка',
            'Обнаружена прерванная загрузка. Продолжить? Приложение заново покажет план изменений.')
        if answer == QMessageBox.StandardButton.Yes:
            self.resume_job()

    def resume_job(self):
        if self.client is None or self.work_store is None:
            return
        try:
            active = self.work_store.snapshot()['active']
            if active is None:
                self.refresh_work_state()
                return
            root = active['root']
            if volume_identity(root) != active.get('volume'):
                raise ValueError('Носитель отличается от исходного или его не удалось проверить.')
            playlists = [resolve_collection(self.client, self.playlists, item) for item in active['collections']]
            if not playlists or any(item is None for item in playlists):
                raise ValueError('Некоторые коллекции недоступны, переименованы или принадлежат другому аккаунту.')
            self.path.setText(root)
            self.refresh_folder_status()
            self.prepare_plans(playlists, root)
        except Exception as exc:
            QMessageBox.warning(self, 'Продолжение загрузки', f'Не удалось продолжить: {exc}')

    def append_operation_detail(self, message):
        if self.event_group is not None:
            QTreeWidgetItem(self.event_group, [message])
        self.mark_notification(message)

    def add_event(self, message):
        self.events.insertTopLevelItem(0, QTreeWidgetItem([message]))
        self.mark_notification(message)

    def mark_notification(self, message):
        self.notification_count = 0 if self.notifications.isVisible() else 1
        self.notify_button.setIcon(self.notify_icon_unread if self.notification_count else self.notify_icon_idle)
        self.notify_button.setToolTip('Есть новые уведомления' if self.notification_count else 'Уведомления')
        if message.strip():
            self.status.setText(message.strip().splitlines()[-1][:160])

    def show_notifications(self):
        if self.notifications.isVisible():
            self.notifications.hide()
            return
        self.notification_count = 0
        self.notify_button.setIcon(self.notify_icon_idle)
        self.notify_button.setToolTip('Уведомления')
        self.notifications.show_below(self.notify_button)

    def refresh_folder_status(self):
        if not hasattr(self, 'local_list'):
            return
        self.update_destination_summary(self.path.text())
        statuses, local, note = inspect_destination(self.client, self.playlists, self.path.text().strip())
        for row, status in enumerate(statuses):
            item = self.list.topLevelItem(row)
            if item is not None:
                saved = status == 'Есть в папке'
                item.setText(1, 'В папке' if saved else status)
                item.setForeground(1, QColor('#c5f43b' if saved else '#a4a8ae'))
                item.setToolTip(1, 'Наличие папки и индекса. Для проверки состава нажмите «Проверить синхронизацию».')
        self.local_list.clear()
        if note:
            self.local_list.addItem(note)
        elif self.client is None:
            self.local_list.addItem('Загрузите коллекцию, чтобы сопоставить папки с плейлистами.')
        elif local:
            self.local_list.addItems(local)
        else:
            self.local_list.addItem('Несопоставленных папок с индексом не найдено.')
        self.nav_buttons[2].setText(f'Только в папке ({len(local)})' if self.client is not None and not note else 'Только в папке')

    def closeEvent(self, event):
        if self.updates.operation == 'download':
            QMessageBox.information(self, 'Идёт обновление', 'Дождитесь окончания загрузки установщика.')
            event.ignore()
            return
        if self.thread is not None or self.auth_thread is not None:
            QMessageBox.information(self, 'Идёт работа', 'Дождитесь окончания операции перед закрытием окна.')
            event.ignore()
        else:
            self.updates.discard_installer()
            event.accept()

    def begin_authorization(self):
        if self.thread is not None or self.auth_thread is not None:
            return
        self.auth_cancel = threading.Event()
        self.auth_result = None
        self.auth_dialog = QDialog(self)
        self.auth_dialog.setWindowTitle('Вход через Яндекс ID')
        self.auth_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.auth_dialog.resize(460, 220)
        layout = QVBoxLayout(self.auth_dialog)
        layout.addWidget(QLabel('Введите код на странице Яндекса и подтвердите доступ.'))
        self.auth_code = QLabel('Получаем код…')
        self.auth_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.auth_code.setObjectName('heading')
        layout.addWidget(self.auth_code)
        self.auth_link = QPushButton('Открыть страницу Яндекса')
        self.auth_link.setEnabled(False)
        self.auth_link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(VERIFY_URL)))
        layout.addWidget(self.auth_link)
        cancel = QPushButton('Отмена')
        cancel.clicked.connect(self.auth_dialog.reject)
        layout.addWidget(cancel)
        self.auth_dialog.rejected.connect(self.auth_cancel.set)
        self.auth_thread = QThread()
        self.auth_worker = AuthWorker(self.auth_cancel)
        self.auth_worker.moveToThread(self.auth_thread)
        self.auth_thread.started.connect(self.auth_worker.run)
        self.auth_worker.code.connect(self.authorization_code)
        self.auth_worker.done.connect(self.authorization_success)
        self.auth_worker.error.connect(self.authorization_error)
        self.auth_worker.finished.connect(self.auth_thread.quit)
        self.auth_worker.finished.connect(self.auth_worker.deleteLater)
        self.auth_thread.finished.connect(self.authorization_finished)
        self.connect_button.setEnabled(False)
        self.settings_connect_button.setEnabled(False)
        self.auth_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.shuffle_button.setEnabled(False)
        self.verify_button.setEnabled(False)
        self.replacement_button.setEnabled(False)
        self.retry_button.setEnabled(False)
        self.resume_button.setEnabled(False)
        self.errors_button.setEnabled(False)
        self.forget_job_button.setEnabled(False)
        self.auth_dialog.open()
        self.auth_thread.start()

    def authorization_code(self, code, url):
        if self.auth_cancel.is_set():
            return
        self.auth_code.setText(code)
        self.auth_link.setEnabled(True)
        QDesktopServices.openUrl(QUrl(VERIFY_URL))

    def authorization_success(self, token):
        if not self.auth_cancel.is_set():
            self.auth_result = token

    def authorization_error(self, message):
        if not self.auth_cancel.is_set():
            self.add_event('Ошибка входа: ' + message)
            self.auth_code.setText('Не удалось выполнить вход. Подробности — в уведомлениях.')

    def authorization_finished(self):
        token = self.auth_result
        self.auth_thread.deleteLater()
        self.auth_thread = None
        self.connect_button.setEnabled(True)
        self.settings_connect_button.setEnabled(True)
        self.auth_button.setEnabled(True)
        self.save_button.setEnabled(True)
        self.shuffle_button.setEnabled(True)
        self.verify_button.setEnabled(True)
        self.replacement_button.setEnabled(True)
        self.refresh_work_state()
        if token:
            self.auth_dialog.accept()
            self.token.setText(token)
            # Сохранение токена и загрузка коллекции используют общий путь.
            self.connect_account()
        else:
            self.auth_dialog.reject()

    def update_progress(self, current, total, label):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(current)
        self.progress_label.setText(f'{current} из {total} треков')
        self.progress_panel.set_overall(current, total)

    def show_progress_panel(self):
        self.progress_panel.show()
        self.progress_panel.raise_()
        self.progress_panel.activateWindow()

    def connect_account(self):
        token = self.token.text().strip()
        if not token:
            QMessageBox.warning(self, 'Вход', 'Откройте настройки и войдите через Яндекс ID или введите токен.')
            self.show_settings()
            return
        try:
            if self.remember.isChecked():
                save_token(token)
            else:
                delete_token()
        except Exception as exc:
            QMessageBox.warning(self, 'Хранение токена', f'Не удалось обновить сохранённый токен: {type(exc).__name__}. Вход не начат.')
            return
        self.start(lambda report: load_playlists(token, report), self.loaded)

    def forget_token(self):
        try:
            delete_token()
        except Exception as exc:
            QMessageBox.warning(self, 'Хранение токена', f'Не удалось удалить токен: {type(exc).__name__}')
            return
        self.token.clear()
        self.remember.setChecked(False)
        self.add_event('Сохранённый токен удалён.')

    def loaded(self, result):
        self.client, self.playlists, sections = result
        self.account_status.setText('Аккаунт подключён')
        self.list.clear()
        self.library.clear()
        seen = set()
        for playlist in self.playlists:
            label = f'{playlist.title} ({playlist.track_count or 0} треков)'
            self.list.addTopLevelItem(QTreeWidgetItem([label]))
            owner = getattr(getattr(playlist, 'owner', None), 'uid', None) or self.client.me.account.uid
            seen.add((str(owner), str(playlist.kind)))
        for section in sections:
            parent = QTreeWidgetItem([f'{section["title"]} ({len(section["entries"])})'])
            self.library.addTopLevelItem(parent)
            collection = section.get('collection')
            if collection is not None:
                row = len(self.playlists)
                self.playlists.append(collection)
                label = f'♥ {collection.title} ({collection.track_count} треков)'
                self.list.addTopLevelItem(QTreeWidgetItem([label]))
                parent.setData(0, Qt.ItemDataRole.UserRole, row)
                parent.setToolTip(0, 'Двойной щелчок — выбрать для сохранения')
            if section['note']:
                QTreeWidgetItem(parent, [section['note']])
            if not section['entries'] and not section['note']:
                QTreeWidgetItem(parent, ['Нет данных в этом разделе'])
            for entry in section['entries']:
                tree_item = QTreeWidgetItem(parent, [entry['text']])
                playlist = entry['playlist']
                if playlist is not None:
                    if isinstance(playlist, Collection):
                        key = (playlist.type, playlist.identifier)
                    else:
                        key = (str(playlist.owner.uid), str(playlist.kind))
                    if key not in seen:
                        seen.add(key)
                        row = len(self.playlists)
                        self.playlists.append(playlist)
                        label = f'{playlist.title} — {section["title"]}'
                        self.list.addTopLevelItem(QTreeWidgetItem([label]))
                        tree_item.setData(0, Qt.ItemDataRole.UserRole, row)
                        tree_item.setToolTip(0, 'Двойной щелчок — выбрать для сохранения')
        self.refresh_folder_status()
        self.filter_playlists()
        self.add_event(f'Доступно плейлистов для синхронизации: {len(self.playlists)}')
        self.refresh_work_state()
        if self.work_store is not None and not self.resume_prompted:
            try:
                active = self.work_store.snapshot()['active']
                if active and all(item.get('account') == str(self.client.me.account.uid) for item in active['collections']):
                    self.resume_prompted = True
                    QTimer.singleShot(0, self.offer_resume)
            except Exception as exc:
                self.add_event(f'Не удалось проверить прерванную загрузку: {type(exc).__name__}')

    def select_library_item(self, item, column):
        row = item.data(0, Qt.ItemDataRole.UserRole)
        if row is not None and 0 <= row < self.list.topLevelItemCount():
            target = self.list.topLevelItem(row)
            self.search.clear()
            self.open_page(0)
            target.setSelected(True)
            self.list.scrollToItem(target)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self.settings_page, 'Выберите папку назначения', '',
                                               QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontUseNativeDialog)
        if path:
            self.path.setText(path)
            self.refresh_folder_status()
            try:
                save_directory(path)
            except Exception as exc:
                self.add_event(f'Не удалось сохранить папку: {exc}')

    def save(self):
        rows = [self.list.indexOfTopLevelItem(item) for item in self.list.selectedItems()]
        root = self.path.text().strip()
        if self.client is None or not rows or not root or not Path(root).is_dir():
            QMessageBox.warning(self, 'Недостаточно данных', 'Выберите плейлисты и существующую папку назначения.')
            return
        if self.work_store is None:
            QMessageBox.warning(self, 'Состояние загрузок', 'Сохранение недоступно: не удалось открыть файл состояния загрузок.')
            return
        try:
            if self.work_store.snapshot()['active'] is not None:
                answer = QMessageBox.question(self, 'Прерванная загрузка',
                    'Уже есть прерванная загрузка. Заменить её новой после подтверждения плана? Список ошибок сохранится.')
                if answer != QMessageBox.StandardButton.Yes:
                    return
        except Exception as exc:
            QMessageBox.warning(self, 'Состояние загрузок', f'Не удалось прочитать состояние: {type(exc).__name__}')
            return
        root = str(Path(root).resolve())
        try:
            save_directory(root)
        except Exception as exc:
            self.add_event(f'Не удалось сохранить папку: {exc}')
        playlists = [self.playlists[row] for row in rows]
        self.prepare_plans(playlists, root)

    def choose_replacement(self):
        selected = self.list.selectedItems()
        if self.client is None or len(selected) != 1:
            QMessageBox.information(self, 'Локальный MP3', 'Выберите одну коллекцию, чтобы открыть список её треков.')
            return
        client = self.client
        collection = self.playlists[self.list.indexOfTopLevelItem(selected[0])]
        account = client.me.account.uid

        def load(report):
            report(f'Загрузка списка треков: {collection.title}')
            owner, _ = location(client, collection, '.')
            full, _ = fetch_collection(client, collection, owner)
            items = {str(item.id): getattr(item, 'track', None) for item in (getattr(full, 'tracks', None) or [])
                     if getattr(item, 'id', None) is not None}
            missing = [key for key, track in items.items() if not getattr(track, 'title', None)]
            for start in range(0, len(missing), 50):
                try:
                    details = client.tracks(missing[start:start + 50]) or []
                except Exception:
                    # Идентификаторы пригодны для выбора даже без ответа каталога.
                    break
                for track in details:
                    key = str(getattr(track, 'id', ''))
                    if key in items:
                        items[key] = track
            tracks = {}
            for track_id, track in items.items():
                artist = ', '.join(a.name for a in (getattr(track, 'artists', None) or []) if a.name)
                title = getattr(track, 'title', None) or ''
                tracks[track_id] = (title, artist)
            return tracks

        def show(tracks):
            if not tracks:
                QMessageBox.information(self, 'Локальный MP3', 'В коллекции нет треков для выбора.')
                return
            try:
                dialog = ReplacementDialog(self, account, collection.title, tracks)
            except (ValueError, RuntimeError, OSError) as exc:
                QMessageBox.warning(self, 'Локальный MP3', f'Не удалось прочитать список замен. {exc}')
                return
            dialog.exec()

        self.start(load, show)

    def verify_selected(self):
        rows = [self.list.indexOfTopLevelItem(item) for item in self.list.selectedItems()]
        root = self.path.text().strip()
        if not root or not Path(root).is_dir():
            QMessageBox.warning(self, 'Проверка', 'Выберите доступную папку назначения.')
            return
        if rows and self.client is None:
            QMessageBox.warning(self, 'Проверка', 'Загрузите коллекцию для проверки выбранных плейлистов.')
            return
        try:
            root = str(Path(root).resolve())
            expected_volume = volume_identity(root)
        except Exception as exc:
            QMessageBox.warning(self, 'Проверка', f'Не удалось проверить носитель: {type(exc).__name__}')
            return
        client = self.client
        playlists = list(self.playlists)

        def verify(report):
            check_cancel(self.cancel_event)
            if volume_identity(root) != expected_volume:
                raise ValueError('Носитель назначения изменился.')
            if rows:
                targets = [(playlists[row], None) for row in rows]
            else:
                known = {location(client, playlist, root)[1]: playlist for playlist in playlists} if client else {}
                targets = [(known.get(folder), folder) for folder in sorted(Path(root).iterdir())
                           if folder.is_dir() and not folder.is_symlink() and not folder.is_junction()
                           and ((folder / '.ympm-index.json').exists()
                                or (folder / '.ympm-index.json').is_symlink())]
                if not targets:
                    return 'В папке назначения нет коллекций с индексом приложения.'
            results = []
            for collection, folder in targets:
                title = collection.title if collection is not None else folder.name
                try:
                    check_cancel(self.cancel_event)
                    if volume_identity(root) != expected_volume:
                        raise ValueError('Носитель назначения изменился.')
                    report(f'Проверка: {title}')
                    if collection is None:
                        result = verify_local_folder(folder, self.cancel_event)
                    else:
                        try:
                            result = verify_collection(client, collection, root, self.cancel_event)
                        except OperationCancelled:
                            raise
                        except Exception as exc:
                            if folder is None or volume_identity(root) != expected_volume:
                                raise
                            result = verify_local_folder(folder, self.cancel_event)
                            result['warnings'].append(
                                'Сверка с сервисом не удалась. ' + diagnose(exc, 'проверка коллекции')['summary'])
                    if volume_identity(root) != expected_volume:
                        raise ValueError('Носитель назначения изменился во время проверки.')
                    results.append(format_verification(result))
                except OperationCancelled:
                    results.append('Проверка остановлена пользователем; показаны завершённые результаты.')
                    break
                except Exception as exc:
                    reason = diagnose(exc, 'проверка коллекции')
                    results.append(f'{title}\nНе удалось проверить: {describe_saved(reason)}')
            return '\n\n'.join(results)

        self.start(verify, self.show_verification, cancellable=True)
        self.cancel_button.setText('Остановить проверку')

    def show_verification(self, result):
        dialog = QDialog(self)
        dialog.setWindowTitle('Результаты проверки синхронизации')
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        label = QLabel('Проверка ничего не скачивает и не удаляет. Совпадение суммы относится к индексу приложения.')
        label.setWordWrap(True)
        layout.addWidget(label)
        details = QTextEdit()
        details.setReadOnly(True)
        details.setPlainText(result)
        layout.addWidget(details)
        close = QPushButton('Закрыть')
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        self.add_event('Проверка коллекций завершена.')
        dialog.exec()

    def prepare_plans(self, playlists, root):
        self.progress_bar.hide()
        self.progress_label.hide()
        try:
            expected_volume = volume_identity(root)
        except Exception as exc:
            QMessageBox.warning(self, 'Папка назначения', f'Не удалось проверить носитель: {exc}')
            return

        def prepare(report):
            plans = []
            replacements = load_replacements(self.client.me.account.uid)
            for playlist in playlists:
                report(f'Подготовка плана: {playlist.title}')
                plans.append(build_plan(self.client, playlist, root, report, replacements))
            return plans

        self.start(prepare, lambda plans: self.confirm_plans(plans, root, expected_volume))

    def shuffle(self):
        rows = [self.list.indexOfTopLevelItem(item) for item in self.list.selectedItems()]
        root = self.path.text().strip()
        if self.client is None or not rows or not root or not Path(root).is_dir():
            QMessageBox.warning(self, 'Недостаточно данных', 'Выберите плейлисты и существующую папку назначения.')
            return
        playlists = [self.playlists[row] for row in rows]

        def prepare(report):
            plans = []
            for playlist in playlists:
                _, folder = location(self.client, playlist, root)
                report(f'Подготовка перемешивания: {playlist.title}')
                plan = build_shuffle_plan(folder, report)
                plan['title'] = playlist.title
                plans.append(plan)
            return plans

        self.start(prepare, self.confirm_shuffle)

    def confirm_shuffle(self, plans):
        lines = []
        for plan in plans:
            lines.append(f'{plan["title"]}\nПапка: {plan["folder"]}\nПереименовать: {len(plan["entries"])}')
            for item in plan['entries']:
                lines.append(f'  {item["old"]} → {item["new"]}')
            for item in plan['skipped']:
                lines.append('  ПРОПУЩЕНО: ' + item)
            lines.append('')
        dialog = QDialog(self)
        dialog.setWindowTitle('План перемешивания')
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Проверьте имена. Порядок воспроизведения зависит от магнитолы.'))
        details = QTextEdit()
        details.setReadOnly(True)
        details.setPlainText('\n'.join(lines))
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Перемешать')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.add_event('Перемешивание отменено.')
            return

        def apply(report):
            results = []
            for plan in plans:
                try:
                    count = apply_shuffle(plan, report)
                    results.append(f'{plan["title"]}: переименовано {count}, пропущено {len(plan["skipped"])}.')
                except Exception as exc:
                    results.append(f'{plan["title"]}: ошибка {type(exc).__name__}: {exc}')
            return '\n'.join(results)

        self.start(apply, self.add_event)

    def confirm_plans(self, plans, root, expected_volume):
        lines = []
        for plan in plans:
            lines.append(f'{plan["playlist"].title}\nПапка: {plan["folder"]}\n'
                         f'Добавить или восстановить: {plan["add"]}; оставить: {plan["existing"]}; '
                         f'удалить: {len(plan["deletes"])}.')
            for entry in plan['deletes']:
                lines.append('  УДАЛИТЬ: ' + entry['name'])
            for name in plan.get('replace', {}).values():
                lines.append('  ЗАМЕНИТЬ ЛОКАЛЬНЫМ MP3: ' + name)
            for conflict in plan['conflicts']:
                label = 'ПРОВЕРИТЬ' if conflict.endswith('требуется отдельная проверка') else 'НЕ УДАЛЯТЬ'
                lines.append(f'  {label}: {conflict}')
            for entry in plan['legacy']:
                lines.append('  БЕЗ ИСХОДНОЙ СУММЫ: ' + entry['name'])
            if not plan['allow_deletions']:
                lines.append('  Полнота списка не подтверждена; возможные удаления предлагаются только для отдельной ручной проверки.')
            lines.append('')
        dialog = QDialog(self)
        dialog.setWindowTitle('План синхронизации')
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Проверьте план. Удалённые файлы могут не попасть в корзину.'))
        details = QTextEdit()
        details.setReadOnly(True)
        details.setPlainText('\n'.join(lines))
        layout.addWidget(details)
        legacy = QCheckBox('Принять текущее состояние перечисленных старых файлов как исходное')
        legacy.setEnabled(any(plan['legacy'] for plan in plans))
        layout.addWidget(legacy)
        layout.addWidget(QLabel('Приложение не может определить, менялись ли эти файлы раньше.'))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Применить план')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.add_event('Синхронизация отменена; файлы не изменены.')
            return
        candidates = [(plan, entry) for plan in plans for entry in plan.get('review_deletes', [])]
        if candidates:
            review = QDialog(self)
            review.setWindowTitle('Отдельная проверка удалений')
            review.resize(780, 500)
            review_layout = QVBoxLayout(review)
            warning = QLabel('Полнота списка сервиса не подтверждена. Отсутствие трека в ответе не доказывает, что вы его удалили. Отметьте только файлы, которые действительно хотите удалить с носителя. Файлы могут не попасть в корзину.')
            warning.setWordWrap(True)
            review_layout.addWidget(warning)
            choices = QListWidget()
            for plan, entry in candidates:
                item = QListWidgetItem(f'{plan["playlist"].title} · {entry["name"]}')
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                choices.addItem(item)
            review_layout.addWidget(choices)
            review_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            review_buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Продолжить с выбранными')
            review_buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отменить синхронизацию')
            review_buttons.accepted.connect(review.accept)
            review_buttons.rejected.connect(review.reject)
            review_layout.addWidget(review_buttons)
            if review.exec() != QDialog.DialogCode.Accepted:
                self.add_event('Синхронизация отменена; файлы не изменены.')
                return
            for number, (plan, entry) in enumerate(candidates):
                if choices.item(number).checkState() == Qt.CheckState.Checked:
                    plan['deletes'].append(entry)
        accept_legacy = legacy.isChecked()
        parallelism = self.parallelism.value()
        try:
            if volume_identity(root) != expected_volume:
                raise ValueError('Носитель изменился после подготовки плана.')
            descriptors = [describe_collection(self.client, plan['playlist']) for plan in plans]
            self.work_store.set_active(root, descriptors, expected_volume)
        except Exception as exc:
            QMessageBox.warning(self, 'Состояние загрузок', f'Не удалось сохранить задание: {exc}')
            return
        total_tracks = sum(len(plan['keys']) for plan in plans)
        self.progress_bar.setRange(0, max(1, total_tracks))
        self.progress_bar.setValue(0)
        self.progress_label.setText(f'Обработано треков: 0 из {total_tracks}')
        self.progress_label.show()
        self.progress_bar.show()
        self.progress_panel.reset(total_tracks)

        def apply(report):
            results = []
            processed = 0
            interrupted = False

            def track_done(label):
                nonlocal processed
                processed += 1
                self.worker.progress_count.emit(processed, total_tracks, label)

            for plan, descriptor in zip(plans, descriptors):
                playlist = plan['playlist']
                try:
                    check_cancel(self.cancel_event)
                    if volume_identity(root) != expected_volume:
                        raise ValueError('Носитель назначения изменился.')
                    if accept_legacy and plan['legacy']:
                        count = establish_baselines(plan)
                        report(f'Зафиксировано текущее состояние файлов: {count}')
                    check_cancel(self.cancel_event)
                    # Проверка повторяется непосредственно перед изменениями.
                    if plan['deletes']:
                        apply_deletions(self.client, plan, report, self.cancel_event)
                    else:
                        # Даже без удалений отменяем устаревший план.
                        from app.sync import snapshot, read_index
                        if snapshot(self.client, playlist, plan['owner']) != plan['keys'] or read_index(plan['folder']) != plan['index']:
                            raise ValueError('Плейлист или индекс изменился после подтверждения; создайте новый план.')
                    check_cancel(self.cancel_event)
                    def track_result(key, status, reason):
                        self.work_store.record_result(descriptor, root, expected_volume, plan['keys'], key, status, reason)

                    result = save_playlist(self.client, playlist, root, report, plan['keys'], track_done,
                                           self.cancel_event, on_track_result=track_result, parallelism=parallelism,
                                           on_transfer=self.worker.transfer.emit,
                                           replacements=plan.get('replacements'), replace_existing=plan.get('replace', {}))
                    results.append(f'{playlist.title}:\nУдалено: {len(plan["deletes"])}. {result.summary}')
                    if result.cancelled or len(result.attempted_keys) < len(plan['keys']):
                        interrupted = True
                        break
                except OperationCancelled:
                    interrupted = True
                    results.append('Загрузка отменена; уже выполненные изменения сохранены.')
                    break
                except Exception as exc:
                    interrupted = True
                    results.append(f'{playlist.title}: ошибка {type(exc).__name__}: {exc}')
                    break
            if not total_tracks:
                self.worker.progress_count.emit(0, 0, 'Нет треков для обработки')
            if not interrupted and not self.cancel_event.is_set():
                self.work_store.finish_active()
            return {'message': '\n\n'.join(results)}

        self.start(apply, self.completed_save, cancellable=True)

    def completed_save(self, result):
        self.refresh_work_state()
        if self.event_group is not None:
            self.event_group.setText(0, result['message'])
            self.event_group = None
            self.mark_notification(result['message'])
        else:
            self.add_event(result['message'])
        if self.retry_batches:
            count = sum(len(batch['keys']) for batch in self.retry_batches)
            self.add_event(f'Доступен повтор для треков с ошибкой: {count}.')

    def retry_failed(self):
        if not self.retry_batches or self.client is None:
            return
        batches = [{'playlist': item['playlist'], 'root': item['root'], 'snapshot': list(item['snapshot']),
                    'keys': set(item['keys']), 'account': item['account'], 'volume': item['volume']} for item in self.retry_batches]
        total = sum(len(batch['keys']) for batch in batches)
        parallelism = self.parallelism.value()
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(0)
        self.progress_label.setText(f'Повтор: 0 из {total}')
        self.progress_label.show()
        self.progress_bar.show()
        self.progress_panel.reset(total)

        def retry(report):
            results, processed = [], 0

            def track_done(label):
                nonlocal processed
                processed += 1
                self.worker.progress_count.emit(processed, total, label)

            for batch in batches:
                try:
                    check_cancel(self.cancel_event)
                    if self.client.me.account.uid != batch['account']:
                        raise ValueError('Аккаунт изменился; повтор отменён.')
                    if not Path(batch['root']).is_dir():
                        raise ValueError('Исходная папка назначения недоступна.')
                    if volume_identity(batch['root']) != batch['volume']:
                        raise ValueError('Носитель отличается от исходного.')
                    plan = build_plan(self.client, batch['playlist'], batch['root'], report)
                    if plan['keys'] != batch['snapshot']:
                        raise ValueError('Состав коллекции изменился; запустите обычную синхронизацию.')
                    check_cancel(self.cancel_event)
                    descriptor = describe_collection(self.client, batch['playlist'])
                    def track_result(key, status, reason):
                        self.work_store.record_result(descriptor, batch['root'], batch['volume'],
                                                      batch['snapshot'], key, status, reason)
                    replacements = load_replacements(self.client.me.account.uid)
                    result = save_playlist(self.client, batch['playlist'], batch['root'], report,
                                           batch['snapshot'], track_done, self.cancel_event, batch['keys'], track_result,
                                           parallelism=parallelism, on_transfer=self.worker.transfer.emit,
                                           replacements=replacements)
                    results.append(f'{batch["playlist"].title}:\n{result.summary}')
                    if result.cancelled:
                        break
                except OperationCancelled:
                    results.append('Повтор отменён; необработанные ошибки сохранены.')
                    break
                except Exception as exc:
                    results.append(f'{batch["playlist"].title}: ошибка {type(exc).__name__}: {exc}')
            return {'message': '\n\n'.join(results)}

        self.start(retry, self.completed_save, cancellable=True)


def main():
    app = QApplication([])
    translator = install_russian(app)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLESHEET)
    window = Window()
    window.show()
    # Ссылка нужна, чтобы объект перевода жил весь срок работы приложения.
    app._russian_translator = translator
    return app.exec()
