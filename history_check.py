"""Offline chronology of page matches. All reference numbers index pages from 1."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime
import re
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit

from sources import is_post, platform, post_id, valid


class _Period(NamedTuple):
    label: str
    first: date
    last: date


def _period(value, today, *, web=True):
    """A year or month denotes a closed interval, never its first day alone.

    Keep the calendar day shown by the publisher, as sources.iso_date does.
    """
    if not isinstance(value, str) or len(value) > 80:
        return None
    value = value.strip()
    if not value.isascii():
        return None
    value = re.sub(r'^(\d{2})\.(\d{2})\.(\d{4})$', r'\3-\2-\1', value)
    value = re.sub(r'^(\d{4}):(\d{2}):(\d{2})', r'\1-\2-\3', value)
    try:
        if re.fullmatch(r'\d{4}', value):
            year = int(value)
            first, last = date(year, 1, 1), date(year, 12, 31)
        elif re.fullmatch(r'\d{4}-\d{2}', value):
            first = date.fromisoformat(value + '-01')
            last = first.replace(day=monthrange(first.year, first.month)[1])
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?'
                          r'(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?)?', value):
            first = last = datetime.fromisoformat(value.replace('Z', '+00:00')).date()
            value = first.isoformat()
        else:
            return None
    except ValueError:
        return None
    # Older archive dates can refer to the photographed object, not its web page.
    if first > today or first.year < (1990 if web else 1800):
        return None
    return _Period(value, first, last)


_TRACKING = {'gclid', 'fbclid', 'yclid', 'msclkid', 'igshid', 'mc_cid', 'mc_eid'}
_SECOND_LEVEL = {'co', 'com', 'org', 'ac', 'net', 'gov', 'edu', 'ne', 'or'}


def _identity(url):
    """Group known platform aliases and posts. Keep content IDs on generic URLs."""
    if not valid(url):
        return None
    p = urlsplit(url)
    try:
        host = p.hostname.rstrip('.').encode('idna').decode().removeprefix('www.')
    except UnicodeError:
        return None
    labels = host.split('.')
    if len(labels) < 2 or not all(re.fullmatch(r'[a-z0-9_-]+', part) for part in labels):
        return None
    # Conservative heuristic, not an ownership or public suffix lookup.
    levels = 3 if len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL else 2
    site = '.'.join(labels[-levels:])
    service = platform(url)
    if service != p.hostname.removeprefix('www.'):
        site = service
        if is_post(service, url):
            uid = post_id(service, url)
            if uid:
                return site, ('post', uid)
    params = [(key, val) for key, val in parse_qsl(p.query, keep_blank_values=True)
              if not key.lower().startswith('utm_') and key.lower() not in _TRACKING]
    # Sorting by key preserves order for repeated parameters.
    return site, (host, p.path.rstrip('/'), tuple(sorted(params, key=lambda pair: pair[0])))


def _match(row):
    status = row.get('status')
    if not isinstance(status, str):
        return ''
    if row.get('compared') == 'SHA-1 файла' and status == 'Совпадает SHA-1':
        return 'sha1'
    if status == 'Идентичный файл':
        return 'sha256'
    if status.split(' · ', 1)[0] in ('Похожая копия', 'Возможно, отражение'):
        return 'preview'
    return ''


def _relation(period, claim):
    if not claim:
        return 'unknown'
    if period.last < claim.first:
        return 'earlier'
    if period.first > claim.last:
        return 'later'
    return 'overlap'


def _refs(numbers):
    return ', '.join(f'[{i}]' for i in numbers)


def _conclusion(claim, invalid, events, earlier, earlier_sites):
    if invalid:
        return ('invalid', 'Проверьте указанную дату',
                'Введите год, месяц или день с 1990 года по сегодня. Например, 2020, 2020-05 или 2020-05-18.')
    if not events:
        return ('empty', 'Недостаточно данных',
                'Нет совпадений с доступной датой страницы или загрузки файла. Нужны ссылки на датированные публикации.')
    if not claim:
        return ('timeline', 'Хронология совпадений',
                'Укажите предполагаемую дату первой публикации, чтобы проверить, есть ли более ранние упоминания.')
    if earlier:
        return ('earlier', 'Есть более ранние даты',
              f'До {claim.label} найдены датированные страницы {_refs(earlier)}. Сайтов — {earlier_sites}. '
                'Проверьте в архиве, был ли этот кадр на странице уже тогда.')
    if any(item['relation'] == 'overlap' for item in events):
        return ('overlap', 'Есть совпадение по времени',
                f'Даты пересекаются с периодом {claim.label}. Более ранних дат среди учтённых совпадений нет. '
                'При такой точности порядок публикаций может быть неизвестен.')
    return ('later', 'Найдены только более поздние даты',
            f'Все учтённые даты позже {claim.label}. По ним нельзя подтвердить или исключить появление кадра в указанный период.')


def assess(pages: list, claimed: str = '', captured: str = '') -> dict:
    """Assess a proposed first web appearance; do not infer priority or authorship.

    An event needs a linked page preview or a Commons digest with its own date.
    A thumbnail never supplies the image or date for another row.
    """
    today = date.today()
    claim = _period(claimed, today)
    shot = _period(captured, today, web=False)
    invalid = not claim and bool(str(claimed or '').strip())
    warnings, thumbnails, conflicts = [], [], []
    if not shot and str(captured or '').strip():
        warnings.append('Дата съёмки некорректна или находится в будущем. Сравнение с ней пропущено.')
    groups = defaultdict(list)
    skipped = defaultdict(list)
    for ref, row in enumerate(pages, 1):
        if not isinstance(row, dict) or not (evidence := _match(row)):
            continue
        compared = row.get('compared')
        if compared == 'Миниатюра поиска':
            thumbnails.append(ref)
            continue
        if row.get('pageStatus') or compared not in ('Превью страницы', 'SHA-1 файла', 'Вложение публикации'):
            skipped['Связь снимка со страницей не проверена'].append(ref)
            continue
        url = row.get('url')
        identity = _identity(url)
        if not identity:
            skipped['Нет корректной ссылки'].append(ref)
            continue
        if compared == 'SHA-1 файла' and (evidence != 'sha1' or urlsplit(url).hostname != 'commons.wikimedia.org'
                                           or not urlsplit(url).path.startswith('/wiki/File:')):
            skipped['Не удалось проверить ссылку на файл Commons'].append(ref)
            continue
        period = _period(row.get('date'), today)
        if not period:
            reason = ('Дата некорректна, раньше 1990 года или в будущем' if row.get('date')
                      else 'Дата публикации неизвестна')
            skipped[reason].append(ref)
            continue
        groups[identity].append((period, ref, evidence))

    events = []
    for (site, _), group in groups.items():
        refs = [ref for _, ref, _ in group]
        # Only use a more precise duplicate if it agrees with all other dates.
        if max(p.first for p, _, _ in group) > min(p.last for p, _, _ in group):
            warnings.append(f'Для одной ссылки указаны разные даты. Исключены {_refs(refs)}.')
            continue
        period, ref, evidence = min(group, key=lambda g: (g[0].last - g[0].first, g[2] == 'preview', g[1]))
        events.append(dict(ref=ref, refs=refs, site=site, date=period.label,
                           relation=_relation(period, claim), evidence=evidence))
        if shot and (shot.first - period.last).days > 1:
            conflicts.append(ref)
    events.sort(key=lambda item: (item['date'], item['ref']))
    earlier = [item['ref'] for item in events if item['relation'] == 'earlier']
    earlier_sites = len({item['site'] for item in events if item['relation'] == 'earlier'})
    if thumbnails:
        warnings.append(f'Совпадения по миниатюрам поиска не учитываются в хронологии — {_refs(thumbnails)}.')
    for reason, refs in skipped.items():
        warnings.append(f'{reason}. Исключены {_refs(refs)}.')
    if conflicts:
        warnings.append(f'Дата страницы или загрузки опережает дату съёмки более чем на сутки — {_refs(conflicts)}. '
                        'Проверьте часы камеры, теги и историю изменений страницы.')
    verdict, title, summary = _conclusion(claim, invalid, events, earlier, earlier_sites)
    return dict(verdict=verdict, title=title, summary=summary,
                caution='Дата относится к странице или загрузке файла. Превью могло измениться. '
                        'Разные сайты могут копировать друг друга. Первая публикация и авторство не установлены.',
                claimed=claim.label if claim else '', captured=shot.label if shot else '',
                sites=len({item['site'] for item in events}), earlierSites=earlier_sites,
                events=events, earlier=earlier, thumbnails=thumbnails, conflicts=conflicts, warnings=warnings)
