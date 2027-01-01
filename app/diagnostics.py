"""Безопасные объяснения ошибок без сохранения токенов и сетевых ссылок."""

import errno
import re


class TrackFailure(Exception):
    def __init__(self, stage, cause, title=''):
        super().__init__(type(cause).__name__)
        self.stage = stage
        self.cause = cause
        self.title = title


def _causes(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        nested = getattr(exc, 'cause', None)
        exc = nested if isinstance(nested, BaseException) else exc.__cause__


def diagnose(exc, stage='запись', title=''):
    if isinstance(exc, TrackFailure):
        stage, title = exc.stage, exc.title
    causes = list(_causes(exc))
    original = causes[-1]
    names = {type(item).__name__ for item in causes}
    status = next((getattr(getattr(item, 'response', None), 'status_code', None)
                   for item in causes if getattr(getattr(item, 'response', None), 'status_code', None)), None)
    if status is None:
        for item in causes:
            if type(item).__name__ in ('NetworkError', 'BadRequestError'):
                match = re.search(r'\b(429|401|403|404|5\d\d)\b', str(item))
                if match:
                    status = int(match.group(1))
                    break
    winerror = next((getattr(item, 'winerror', None) for item in causes if getattr(item, 'winerror', None)), None)
    number = next((getattr(item, 'errno', None) for item in causes if getattr(item, 'errno', None)), None)
    if status == 429:
        code = 'rate_limit'
        summary = 'Сервис временно ограничил число запросов или одновременных загрузок (HTTP 429).'
        advice = 'Подождите, уменьшите число одновременных загрузок до 1–2 и повторите ошибки.'
    elif status in (401, 403) or 'UnauthorizedError' in names:
        code = 'access'
        summary = 'Сервис отказал в доступе к треку или аккаунту.'
        advice = 'Проверьте, что трек воспроизводится в Яндекс Музыке, и при необходимости войдите в аккаунт заново.'
    elif status == 404 or 'NotFoundError' in names:
        code = 'not_found'
        summary = 'Сервис не нашёл трек или данные для его загрузки.'
        advice = 'Проверьте доступность трека в приложении и обновите коллекцию.'
    elif status is not None and 500 <= status <= 599:
        code = 'server'
        summary = f'Сервис вернул ошибку HTTP {status}.'
        advice = 'Подождите и повторите загрузку позже.'
    elif names.intersection({'Timeout', 'ConnectTimeout', 'ReadTimeout', 'TimedOutError'}):
        code = 'timeout'
        summary = 'Не удалось дождаться ответа сервиса.'
        advice = 'Проверьте соединение и повторите загрузку; при повторении уменьшите число потоков.'
    elif names.intersection({'ConnectionError', 'ProxyError', 'SSLError', 'NetworkError', 'RequestException'}):
        code = 'network'
        summary = 'Возникла ошибка сети или соединения с сервисом; точная причина не определена.'
        advice = 'Проверьте интернет и повторите загрузку позже.'
    elif number == errno.ENOSPC or winerror in (39, 112):
        code = 'space'
        summary = 'На носителе недостаточно свободного места.'
        advice = 'Освободите место или выберите другой носитель и повторите загрузку.'
    elif isinstance(original, PermissionError) or winerror in (5, 32):
        code = 'permission'
        summary = 'Не удалось записать файл: доступ запрещён или файл занят.'
        advice = 'Проверьте доступ к папке и закройте программы, использующие файл.'
    elif isinstance(original, FileExistsError):
        code = 'collision'
        summary = 'Файл с таким именем уже существует; он не был перезаписан.'
        advice = 'Проверьте файл в папке или выберите другое назначение.'
    elif str(original) == 'MP3 недоступен для этого трека.':
        code = 'mp3_unavailable'
        summary = 'Сервис не предоставил трек в MP3.'
        advice = 'Проверьте доступность трека в Яндекс Музыке и повторите позже.'
    elif str(original) == 'Аудиофайл загружен не полностью.':
        code = 'incomplete'
        summary = 'Передача файла завершилась до получения всех данных.'
        advice = 'Проверьте подключение и повторите загрузку.'
    else:
        code = 'unknown'
        summary = 'Не удалось определить точную причину ошибки.'
        advice = 'Повторите загрузку и проверьте доступность трека и папки назначения.'
    details = type(original).__name__
    if status:
        details += f', HTTP {status}'
    if number is not None:
        details += f', код ОС {number}'
    if winerror is not None:
        details += f', Windows {winerror}'
    return {'code': code, 'summary': summary, 'advice': advice, 'stage': stage,
            'technical': details, 'title': str(title).replace('\n', ' ').replace('\r', ' ')[:200]}


def describe_saved(reason):
    if isinstance(reason, dict):
        title = reason.get('title', '')
        header = (title + ': ' if title else '') + reason.get('summary', 'Ошибка загрузки.')
        return f'{header}\n    Что попробовать: {reason.get("advice", "Повторите загрузку.")}\n    Этап: {reason.get("stage", "неизвестен")}; детали: {reason.get("technical", "недоступны")}'
    if reason == 'UnauthorizedError':
        advice = 'Проверьте доступность трека в Яндекс Музыке и при необходимости войдите заново.'
    elif reason == 'NetworkError':
        advice = 'Проверьте интернет и повторите загрузку; код ответа сервиса не сохранился.'
    else:
        advice = 'Повторите загрузку, чтобы получить уточнённую причину.'
    return f'{reason}: подробности старой ошибки не сохранились.\n    Что попробовать: {advice}'
