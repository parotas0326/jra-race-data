"""Turn an owner request or workflow input into validated CLI arguments."""
import json
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def parse_request(text, today=None):
    today = today or datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    pattern = r'^(?:\[(予想|動作確認)\]\s*)?(?:(\d{4}-\d{2}-\d{2})\s+)?(東京|中山|京都|阪神|中京|札幌|函館|福島|新潟|小倉)\s*([1-9]|1[0-2])[RＲ](?:を予想して)?$'
    match = re.fullmatch(pattern, text.strip())
    if not match:
        raise ValueError('依頼形式は「[予想] 2026-11-29 東京5R」です。日付省略時は日本時間の当日です')
    kind, date, course, race = match.groups()
    date = date or today
    datetime.strptime(date, '%Y-%m-%d')
    return dict(date=date, course=course, race=int(race), historical_smoke=kind == '動作確認')


def main():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    if os.environ['GITHUB_EVENT_NAME'] == 'issues':
        issue = event['issue']
        if issue['user']['login'] != event['repository']['owner']['login']:
            raise ValueError('Only the repository owner may start issue predictions')
        args = parse_request(issue['title'])
    else:
        args = parse_request(os.environ['REQUEST_TEXT'])
        if os.getenv('SMOKE_TEST') == 'true':
            args['historical_smoke'] = True
    run_id = os.environ['GITHUB_RUN_ID']
    attempt = os.environ['GITHUB_RUN_ATTEMPT']
    if not re.fullmatch(r'\d+', run_id) or not re.fullmatch(r'\d+', attempt):
        raise ValueError('Invalid workflow identifiers')
    args['out'] = f'predictions/{args["date"]}_{args["course"]}_{args["race"]:02d}R_{run_id}_{attempt}'
    Path('request.json').write_text(json.dumps(args, ensure_ascii=False), encoding='utf-8')
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
        stream.write('out=' + args['out'] + '\n')
    print(json.dumps(args, ensure_ascii=False))


if __name__ == '__main__':
    main()
