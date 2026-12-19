#!/usr/bin/env python3
"""Fetches Booking.com iCal feeds and writes sanitized availability JSON."""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.request import Request, urlopen

DATA_PATH = Path('data/calendar-availability.json')
ISO_DATE = '%Y-%m-%d'

COTTAGE_SOURCES: Dict[str, str] = {
    '1': os.environ.get('BOOKING_CALENDAR_1', ''),
    '2': os.environ.get('BOOKING_CALENDAR_2', ''),
}


# The workflow can publish valid updates before reporting a source failure.
SOURCE_FAILURE = 3


def _unfold_ics_lines(text: str) -> Iterable[str]:
    """Unfolds ICS lines according to RFC 5545."""
    prev = None
    for raw_line in text.splitlines():
        if raw_line.startswith((' ', '\t')) and prev is not None:
            prev += raw_line[1:]
        else:
            if prev is not None:
                yield prev
            prev = raw_line
    if prev is not None:
        yield prev


def _parse_ics_datetime(value: str) -> datetime:
    value = value.strip()
    tz = None
    if value.endswith('Z'):
        value = value[:-1]
        tz = timezone.utc

    fmt: Optional[str]
    if len(value) == 8 and value.isdigit():
        fmt = '%Y%m%d'
    elif len(value) == 13 and value[8] == 'T':
        fmt = '%Y%m%dT%H%M'
    elif len(value) == 15 and value[8] == 'T':
        fmt = '%Y%m%dT%H%M%S'
    else:
        raise ValueError(f'Unsupported ICS datetime format: {value!r}')

    parsed = datetime.strptime(value, fmt)
    if fmt == '%Y%m%d':
        return datetime(parsed.year, parsed.month, parsed.day)
    if tz is not None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed


def _to_date(value: datetime) -> date:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.date()


def _parse_events(text: str) -> List[Tuple[date, date]]:
    events: List[Tuple[date, date]] = []
    components: List[str] = []
    event_data: Dict[str, str] = {}
    finished = False

    for line in _unfold_ics_lines(text.lstrip('\ufeff')):
        if not line:
            continue
        key, separator, value = line.partition(':')
        field = key.split(';', 1)[0].upper()
        if finished or not separator or not field:
            raise ValueError('Invalid calendar line')
        if field == 'BEGIN':
            component = value.upper()
            if not components and component != 'VCALENDAR':
                raise ValueError('Expected VCALENDAR')
            if components and component == 'VCALENDAR':
                raise ValueError('Nested calendar')
            if component == 'VEVENT':
                if components != ['VCALENDAR']:
                    raise ValueError('Nested event')
                event_data = {}
            components.append(component)
        elif not components:
            raise ValueError('Missing calendar')
        elif field == 'END':
            component = components.pop()
            if component != value.upper():
                raise ValueError('Unmatched component')
            if component == 'VEVENT':
                start = _to_date(_parse_ics_datetime(event_data.get('DTSTART', '')))
                end = _to_date(_parse_ics_datetime(event_data.get('DTEND', '')))
                if end <= start:
                    raise ValueError('Invalid interval')
                events.append((start, end))
            finished = not components
        elif field in {'DTSTART', 'DTEND'} and components[-1] == 'VEVENT':
            if field in event_data:
                raise ValueError('Duplicate date')
            event_data[field] = value.strip()

    if not finished:
        raise ValueError('Incomplete calendar')
    return events


def _merge_intervals(intervals: Iterable[Tuple[date, date]]) -> List[Tuple[date, date]]:
    sorted_intervals = sorted(intervals, key=lambda item: item[0])
    merged: List[Tuple[date, date]] = []
    for start, end in sorted_intervals:
        if not merged:
            merged.append((start, end))
            continue
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def _fetch_ics(url: str) -> str:
    request = Request(url, headers={'User-Agent': 'availability-sync/1.0'})
    with urlopen(request, timeout=30) as response:  # nosec B310
        charset = response.headers.get_content_charset() or 'utf-8'
        return response.read().decode(charset)


def _valid_intervals(intervals: object) -> bool:
    if not isinstance(intervals, list):
        return False
    for item in intervals:
        if not isinstance(item, dict) or set(item) != {'start', 'end'}:
            return False
        try:
            start = date.fromisoformat(item['start'])
            end = date.fromisoformat(item['end'])
        except (TypeError, ValueError):
            return False
        if start >= end or start.isoformat() != item['start'] or end.isoformat() != item['end']:
            return False
    return True


def main() -> int:
    previous = {}
    if DATA_PATH.exists():
        previous = json.loads(DATA_PATH.read_text(encoding='utf-8'))['cottages']

    cottages = {}
    failed = []
    for cottage_id, url in COTTAGE_SOURCES.items():
        try:
            if not url:
                raise ValueError('Missing source')
            intervals = _merge_intervals(_parse_events(_fetch_ics(url)))
        except Exception as exc:
            # Exception messages may contain secret URLs or private event data.
            print(f'Не вдалося оновити календар {cottage_id} ({type(exc).__name__}).',
                  file=sys.stderr)
            failed.append(cottage_id)
            if _valid_intervals(previous.get(cottage_id)):
                cottages[cottage_id] = previous[cottage_id]
            continue

        cottages[cottage_id] = [
            {'start': start.strftime(ISO_DATE), 'end': end.strftime(ISO_DATE)}
            for start, end in intervals
        ]

    if cottages.keys() != COTTAGE_SOURCES.keys():
        print('Бракує попередніх даних. Файл не оновлено.', file=sys.stderr)
        return 1

    if failed:
        print('Збережено попередні інтервали для котеджів ' + ', '.join(failed),
              file=sys.stderr)
    if cottages == previous:
        if failed:
            return SOURCE_FAILURE
        print('Дані календарів не змінилися. Оновлення не потрібне.')
        return 0

    payload = {
        'generatedAt': datetime.now(timezone.utc).isoformat(),
        'cottages': cottages,
    }

    new_content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(new_content + '\n', encoding='utf-8')
    print('Оновлено файл календарів.')
    return SOURCE_FAILURE if failed else 0


if __name__ == '__main__':
    sys.exit(main())
