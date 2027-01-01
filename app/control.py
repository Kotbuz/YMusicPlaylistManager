"""Совместная отмена безопасных операций синхронизации."""


class OperationCancelled(Exception):
    pass


def check_cancel(event):
    if event is not None and event.is_set():
        raise OperationCancelled('Операция отменена пользователем.')
