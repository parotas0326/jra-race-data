"""Strict allowlist extraction from Sportsnavi's entry table (never results)."""
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import pandas as pd
from bs4 import BeautifulSoup

BASE = 'https://sports.yahoo.co.jp'
COURSES = {'札幌': '01', '函館': '02', '福島': '03', '新潟': '04',
           '東京': '05', '中山': '06', '中京': '07', '京都': '08', '阪神': '09', '小倉': '10'}
ENTRY_COLUMNS = ['date', 'course', 'race', 'surface', 'distance', 'horseNumber',
                 'horse', 'jockey', 'trainer', 'scheduled_start_at', 'status']


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url):
    # Only the public read endpoints used by this adapter; no user-supplied hosts.
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.netloc != 'sports.yahoo.co.jp':
        raise ValueError('Unsupported data source')
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0 (JRA-AI-Research/STEP66)'})
    with urlopen(request, timeout=25) as response:
        if urlparse(response.url).netloc != parsed.netloc:
            raise ValueError('Unexpected source redirect')
        body = response.read(5_000_001)
    if len(body) > 5_000_000:
        raise ValueError('Source response too large')
    return body, utc_now()


def required_match(pattern, text, label):
    match = re.search(pattern, text)
    if not match:
        raise ValueError('Source field unavailable: ' + label)
    return match


def parse_entries(body, url, fetched_at, expected_date, expected_course, expected_race):
    soup = BeautifulSoup(body, 'html.parser')
    info = soup.select_one('.hr-predictRaceInfo')
    table = soup.select_one('table.hr-table:has(tbody[data-denma-sort-body])')
    if info is None or table is None:
        raise ValueError('出馬表が未掲載・掲載終了、またはページ形式が変更されています')
    headings = [th.get_text('', strip=True) for th in table.select('thead th')]
    if len(headings) != 8 or headings[:2] != ['枠番', '馬番'] or not headings[2].startswith('馬名'):
        raise ValueError('Entry table schema changed')
    text = info.get_text(' ', strip=True)
    if '障害' in text or '中止' in text:
        raise ValueError('障害・中止レースは対象外')
    y, m, d = required_match(r'(\d{4})年(\d{1,2})月(\d{1,2})日', text, 'date').groups()
    date = f'{int(y):04d}-{int(m):02d}-{int(d):02d}'
    meeting, course, day = required_match(r'(\d+)回(' + '|'.join(COURSES) + r')(\d+)日', text, 'meeting').groups()
    rnode = info.select_one('.hr-predictRaceInfo__raceNumber')
    race = int(required_match(r'^(\d{1,2})R$', rnode.get_text(strip=True) if rnode else '', 'race').group(1))
    hour, minute = required_match(r'(\d{1,2}):(\d{2})発走', text, 'start time').groups()
    surface, distance = required_match(r'(ダート|芝)[^\d]*([\d,]+)m', text, 'surface/distance').groups()
    start = f'{date}T{int(hour):02d}:{minute}:00+09:00'
    if (date, course, race) != (expected_date, expected_course, expected_race):
        raise ValueError(f'Request/source mismatch: {date} {course}{race}R')
    code = f'{int(y) % 100:02d}{COURSES[course]}{int(meeting):02d}{int(day):02d}{race:02d}'
    if urlparse(url).path.rstrip('/') != f'/keiba/race/denma/{code}':
        raise ValueError('Source URL does not match race metadata')
    rows = []
    for tr in table.select('tbody[data-denma-sort-body] > tr'):
        cells = tr.find_all('td', recursive=False)
        if len(cells) != 8:
            raise ValueError('Incomplete entry row')
        number = int(cells[1].get_text(strip=True))
        if str(number) != tr.get('data-uma-ban'):
            raise ValueError('Horse number mismatch')
        row_text = tr.get_text(' ', strip=True)
        status = 'scratched' if '取消' in row_text else 'excluded' if '除外' in row_text else 'active'
        values = {}
        for key, cell, directory in [('horse', cells[2], 'horse'), ('jockey', cells[3], 'jockey'), ('trainer', cells[4], 'trainer')]:
            link = cell.select_one(f'a[href^="/keiba/directory/{directory}/"]')
            value = link.get_text(' ', strip=True) if link else ''
            if not value and status == 'active':
                raise ValueError(f'Missing {key} for horse {number}')
            # Preserve source spelling, including spaces, as used by frozen training.
            values[key] = value
        rows.append(dict(date=date, course=course, race=race, surface=surface,
                         distance=int(distance.replace(',', '')), horseNumber=number,
                         scheduled_start_at=start, status=status, **values))
    if not rows:
        raise ValueError('Empty entry table')
    numbers = [row['horseNumber'] for row in rows]
    if sorted(numbers) != list(range(1, len(rows) + 1)):
        raise ValueError('馬番が重複または欠落しています。部分出馬表として停止します')
    update_node = soup.select_one('.hr-tableNote__update')
    updated_at = None
    if update_node:
        match = required_match(r'(\d{4})/(\d{2})/(\d{2})\s+(\d{2}):(\d{2})', update_node.get_text(' ', strip=True), 'source timestamp')
        yy, mm, dd, hh, mi = match.groups()
        updated_at = f'{yy}-{mm}-{dd}T{hh}:{mi}:00+09:00'
    title = info.select_one('.hr-predictRaceInfo__title')
    meta = dict(race_id=f'{date.replace("-", "")}_{course}_{race:02d}R', race_date=date,
                course=course, race_number=race, scheduled_start_at=start,
                surface=surface, distance=int(distance.replace(',', '')),
                race_name=title.get_text(' ', strip=True) if title else '未取得',
                input_source=url, input_fetched_at=fetched_at,
                source_updated_at=updated_at, raw_sha256=sha256(body),
                declared_entry_count=len(rows), provider_race_id=code,
                source_kind='sportsnavi_entry_table',
                unused_source_fields=['odds', 'popularity', 'body_weight', 'weather', 'track_condition', 'pedigree'])
    return pd.DataFrame(rows, columns=ENTRY_COLUMNS), meta


def resolve_race(date, course, race):
    """Read the site's calendar links, never guess meeting or day numbers."""
    if course not in COURSES or not 1 <= race <= 12:
        raise ValueError('Invalid course/race')
    day = datetime.strptime(date, '%Y-%m-%d')
    url = f'{BASE}/keiba/schedule/monthly?year={day.year}&month={day.month}'
    body, _ = fetch(url)
    soup = BeautifulSoup(body, 'html.parser')
    meetings = set()
    for a in soup.select('a[href^="/keiba/race/list/"]'):
        cell = a.find_parent('td')
        match = re.search(r'^\s*(\d+)日', cell.get_text(' ', strip=True) if cell else '')
        code_match = re.fullmatch(r'/keiba/race/list/(\d{8})', a['href'])
        if match and code_match and int(match.group(1)) == day.day:
            code = code_match.group(1)
            if code[:2] == day.strftime('%y') and code[2:4] == COURSES[course]:
                meetings.add(code)
    if len(meetings) != 1:
        raise ValueError(f'{date} {course} の開催を一意に確認できません（開催なし・未掲載の可能性）')
    meeting_code = meetings.pop()
    body, _ = fetch(f'{BASE}/keiba/race/list/{meeting_code}')
    soup = BeautifulSoup(body, 'html.parser')
    candidates = set()
    for a in soup.select('a[href]'):
        match = re.search(r'/keiba/race/(?:denma|index|result)/(\d{10})(?:[/?]|$)', a['href'])
        if match:
            code = match.group(1)
            if code[:8] == meeting_code and int(code[-2:]) == race:
                candidates.add(code)
    if len(candidates) != 1:
        raise ValueError(f'{date} {course}{race}R の出馬表を一意に特定できません（開催なし・未掲載の可能性）')
    return f'{BASE}/keiba/race/denma/{candidates.pop()}'
