"""Панель хода параллельной загрузки и средней скорости передачи."""

import time
from collections import deque

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QHBoxLayout,
                               QLabel, QProgressBar, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

_LABELS = {'preparing': 'Подготовка', 'downloading': 'Загрузка', 'processing': 'Запись тегов',
           'unavailable': 'Недоступен в сервисе',
           'done': 'Сохранён', 'error': 'Ошибка · наведите курсор', 'cancelled': 'Отменён'}
_FINAL = {'done', 'error', 'cancelled', 'unavailable'}


class ProgressPanel(QDialog):
    speed_changed = Signal(str)
    cancel_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Ход загрузки')
        self.resize(820, 460)
        layout = QVBoxLayout(self)
        heading = QHBoxLayout()
        self.summary = QLabel('Загрузка ещё не началась')
        self.speed = QLabel('Скорость: 0 КБ/с')
        heading.addWidget(self.summary, 1)
        heading.addWidget(self.speed)
        layout.addLayout(heading)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Коллекция / трек', 'Прогресс', 'Состояние'])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        footer = QHBoxLayout()
        self.hint = QLabel('Скорость усредняется за последние 3 секунды.')
        self.hint.setObjectName('muted')
        footer.addWidget(self.hint, 1)
        self.cancel_button = QPushButton('Отменить загрузку')
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        footer.addWidget(self.cancel_button)
        close = QPushButton('Скрыть')
        close.clicked.connect(self.hide)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.update_speed)
        self.timer.start()
        self.reset(0)
        self.cancel_button.setEnabled(False)

    def reset(self, total):
        self.table.setRowCount(0)
        self.rows = {}
        self.track_bytes = {}
        self.phases = {}
        self.completed = set()
        self.bytes_received = 0
        self.samples = deque([(time.monotonic(), 0)])
        self.summary.setText(f'Обработано: 0 из {total}')
        self.speed.setText('Скорость: 0 КБ/с')
        self.speed_changed.emit('0 КБ/с')
        self.cancel_button.setEnabled(True)

    def set_overall(self, current, total):
        self.summary.setText(f'Обработано: {current} из {total}')

    def finish(self):
        self.cancel_button.setEnabled(False)
        self.speed.setText('Скорость: 0 КБ/с')
        self.speed_changed.emit('0 КБ/с')
        for key, phase in list(self.phases.items()):
            if phase not in _FINAL:
                self.update_track({'id': key, 'phase': 'cancelled'})

    def _remove_row(self, key):
        row = self.rows.pop(key)
        self.table.removeRow(row)
        self.track_bytes.pop(key, None)
        self.phases.pop(key, None)
        self.rows = {other: (value - 1 if value > row else value) for other, value in self.rows.items()}

    def _trim(self):
        if self.table.rowCount() >= 100:
            for key in list(self.rows):
                if self.phases.get(key) in _FINAL:
                    self._remove_row(key)
                    return

    def update_track(self, event):
        key = event.get('id')
        if not key or key in self.completed:
            return
        if key not in self.rows:
            self._trim()
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.rows[key] = row
            self.table.setItem(row, 0, QTableWidgetItem(''))
            bar = QProgressBar()
            bar.setRange(0, 0)
            bar.setTextVisible(False)
            self.table.setCellWidget(row, 1, bar)
            self.table.setItem(row, 2, QTableWidgetItem(''))
        row = self.rows[key]
        if event.get('title'):
            title = f'{event.get("collection", "")} · {event["title"]}'
            self.table.item(row, 0).setText(title)
            self.table.item(row, 0).setToolTip(title)
        phase = event.get('phase')
        if phase and self.phases.get(key) not in _FINAL:
            self.phases[key] = phase
            self.table.item(row, 2).setText(_LABELS.get(phase, phase))
        if phase == 'error' and event.get('summary'):
            self.table.item(row, 2).setToolTip(f'{event["summary"]}\nЧто попробовать: {event.get("advice", "")}')
        if 'bytes' in event:
            count = max(0, int(event['bytes']))
            previous = self.track_bytes.get(key, 0)
            self.bytes_received += max(0, count - previous)
            self.track_bytes[key] = max(previous, count)
            bar = self.table.cellWidget(row, 1)
            total = event.get('total')
            if isinstance(total, int) and total > 0:
                bar.setRange(0, 1000)
                bar.setValue(min(1000, int(count * 1000 / total)))
                bar.setTextVisible(True)
            else:
                bar.setRange(0, 0)
                bar.setTextVisible(False)
                if self.phases.get(key) == 'downloading':
                    self.table.item(row, 2).setText('Загрузка · размер неизвестен')
        if phase == 'done':
            self.completed.add(key)
            self._remove_row(key)
        elif phase in _FINAL:
            bar = self.table.cellWidget(row, 1)
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)

    def update_speed(self):
        now = time.monotonic()
        self.samples.append((now, self.bytes_received))
        while len(self.samples) > 2 and self.samples[1][0] <= now - 3:
            self.samples.popleft()
        elapsed = now - self.samples[0][0]
        rate = (self.bytes_received - self.samples[0][1]) / elapsed if elapsed > 0 else 0
        if not any(value == 'downloading' for value in self.phases.values()):
            rate = 0
        if rate >= 1024 * 1024:
            text = f'{rate / (1024 * 1024):.1f} МБ/с'
        else:
            text = f'{rate / 1024:.0f} КБ/с'
        self.speed.setText('Скорость: ' + text)
        self.speed_changed.emit(text)
