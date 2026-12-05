"""Result-only process: requires a sealed prediction before retrieving results."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

from .source import required_match, sha256, utc_now


def verify_saved(directory):
    directory = Path(directory)
    record = json.loads((directory / 'prediction_record.json').read_text())
    if record['status'] != 'complete':
        raise ValueError('Prediction is not sealed')
    for name, digest in record['files'].items():
        if Path(name).name != name or sha256((directory / name).read_bytes()) != digest:
            raise ValueError('Saved prediction changed: ' + name)
    return record


def parse_official_result(body, source_meta):
    soup = BeautifulSoup(body, 'html.parser')
    table = next((t for t in soup.find_all('table') if t.select_one('th.place') and t.select_one('th.horse')), None)
    if table is None:
        raise ValueError('Official result table unavailable')
    header = table.select_one('.race_header')
    if header is None:
        raise ValueError('Result race metadata unavailable')
    text = header.get_text(' ', strip=True)
    y, m, d = required_match(r'(\d{4})年(\d+)月(\d+)日', text, 'result date').groups()
    date = f'{int(y):04d}-{int(m):02d}-{int(d):02d}'
    image = header.select_one('.race_number img[alt]')
    race = int(required_match(r'(\d+)レース', image['alt'] if image else '', 'result race').group(1))
    course = required_match(r'\d+回(札幌|函館|福島|新潟|東京|中山|中京|京都|阪神|小倉)\d+日', text, 'result course').group(1)
    surface = required_match(r'（(芝|ダート)', text, 'result surface').group(1)
    distance = int(required_match(r'([\d,]+)\s*メートル', text, 'result distance').group(1).replace(',', ''))
    hour, minute = required_match(r'(\d+)時(\d+)分', text, 'result start').groups()
    start = f'{date}T{int(hour):02d}:{int(minute):02d}:00+09:00'
    observed = (date, course, race, surface, distance, start)
    expected = tuple(source_meta[k] for k in ['race_date', 'course', 'race_number', 'surface', 'distance', 'scheduled_start_at'])
    if observed != expected:
        raise ValueError('Official result belongs to another race or race conditions changed')
    rows = []
    for tr in table.select('tbody > tr'):
        def value(selector):
            node = tr.select_one(selector)
            if node is None:
                raise ValueError('Incomplete official result row: ' + selector)
            return node.get_text(' ', strip=True)
        number = int(value('td.num'))
        place = value('td.place')
        if not place.isdigit() and place not in ['中止', '失格', '取消', '除外']:
            raise ValueError('Unknown result status: ' + place)
        horse_node = tr.select_one('td.horse a') or tr.select_one('td.horse')
        rows.append(dict(horse_number=number, horse_name=horse_node.get_text(' ', strip=True),
                         actual_finish=int(place) if place.isdigit() else None, result_status=place,
                         jockey=value('td.jockey a'), trainer=value('td.trainer a')))
    result = pd.DataFrame(rows)
    if result.empty or result.horse_number.duplicated().any():
        raise ValueError('Empty/duplicate official results')
    return result


def comparison(predictions, results):
    if set(predictions.horse_number) != set(results.horse_number):
        raise ValueError('Prediction/result runner numbers do not match; do not silently drop runners')
    joined = predictions.merge(results, on=['horse_number', 'horse_name'], validate='one_to_one')
    if len(joined) != len(predictions):
        raise ValueError('Prediction/result horse identities do not match')
    joined = joined.sort_values('rank')
    winners = joined[joined.actual_finish.eq(1)]
    if winners.empty:
        raise ValueError('No official winner')
    changes = joined.result_status.isin(['取消', '除外']).any()
    dead_heat = len(winners) > 1
    comparable = not changes and not dead_heat
    y = joined.actual_finish.eq(1).astype(int)
    first = joined.iloc[0]
    metrics = dict(runners=len(joined), top_pick=first.horse_name,
                   top_pick_actual_finish=int(first.actual_finish) if pd.notna(first.actual_finish) else None,
                   top_pick_win=bool(first.actual_finish == 1),
                   top_pick_top3=bool(first.actual_finish <= 3) if pd.notna(first.actual_finish) else False,
                   winning_horse_prediction_ranks=[int(x) for x in winners['rank']],
                   dead_heat=dead_heat, late_cancellation=bool(changes),
                   brier_per_horse=float(np.mean((joined.win_probability-y)**2)) if comparable else None,
                   winner_logloss=float(-np.log(winners.win_probability.iloc[0])) if comparable else None,
                   independent_accuracy_evidence=False)
    return joined, metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prediction-dir', required=True)
    parser.add_argument('--result-url', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    directory = Path(args.prediction_dir)
    record = verify_saved(directory)  # MUST precede result fetch.
    if pd.Timestamp(record['saved_at']) >= pd.Timestamp(utc_now()):
        raise ValueError('Prediction timestamp is not in the past')
    meta = json.loads((directory / 'source.json').read_text())
    if pd.Timestamp(meta['scheduled_start_at']) >= pd.Timestamp(utc_now()):
        raise ValueError('Race has not started')
    url = urlparse(args.result_url)
    if url.scheme != 'https' or url.netloc != 'www.jra.go.jp' or url.path != '/JRADB/accessS.html':
        raise ValueError('Official JRA result endpoint required')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    with urlopen(Request(args.result_url, headers={'User-Agent': 'Mozilla/5.0 (JRA-AI-Research/STEP66)'}), timeout=25) as response:
        if urlparse(response.url).netloc != 'www.jra.go.jp':
            raise ValueError('Unexpected result redirect')
        body = response.read(5_000_001)
    if len(body) > 5_000_000:
        raise ValueError('Result response too large')
    fetched_at = utc_now()
    results = parse_official_result(body, meta)
    predictions = pd.read_csv(directory / 'predictions.csv')
    excluded = pd.read_csv(directory / 'excluded.csv')
    # Remove only explicitly excluded-at-prediction runners, and verify their status.
    for runner in excluded.itertuples():
        found = results[results.horse_number.eq(runner.horseNumber)]
        if len(found) != 1 or found.iloc[0].result_status not in ['取消', '除外']:
            raise ValueError('Pre-race cancellation disagrees with official result')
    results = results[~results.horse_number.isin(excluded.horseNumber)]
    joined, metrics = comparison(predictions, results)
    # Cross-check pre-race entities after saving prediction, never feed changes back.
    entry = pd.read_csv(directory / 'entries.csv').set_index('horseNumber')
    normalize = lambda x: re.sub(r'\s+', '', str(x))
    disagreements = []
    for r in results.itertuples():
        for entity in ['jockey', 'trainer']:
            if normalize(entry.loc[r.horse_number, entity]) != normalize(getattr(r, entity)):
                disagreements.append(dict(horse_number=r.horse_number, field=entity))
    metrics['entry_result_entity_disagreements'] = disagreements
    metrics.update(result_source=args.result_url, result_fetched_at=fetched_at,
                   prediction_saved_at=record['saved_at'], result_source_sha256=sha256(body),
                   prediction_sha256=record['files']['predictions.csv'],
                   prediction_status=record['prediction_status'])
    (out / 'official_result.html').write_bytes(body)
    results.to_csv(out / 'actual_results.csv', index=False, encoding='utf-8-sig')
    joined.to_csv(out / 'comparison.csv', index=False, encoding='utf-8-sig')
    (out / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = [f'# {meta["race_date"]} {meta["course"]}{meta["race_number"]}R 再現動作確認・結果照合', '',
             '終了後の再現テストです。独立した予測精度の証明でも実戦成績でもありません。', '',
             '|予想順位|馬番|馬名|推定勝率|実際の着順|', '|---:|---:|---|---:|---:|']
    for r in joined.itertuples():
        lines.append(f'|{r.rank}|{r.horse_number}|{r.horse_name}|{r.win_probability:.2%}|{r.result_status}|')
    lines += ['', f'本命：{metrics["top_pick"]}、実際：{metrics["top_pick_actual_finish"]}着。',
              f'勝ち馬の予想順位：{metrics["winning_horse_prediction_ranks"]}。',
              f'Brier：{metrics["brier_per_horse"]}／勝ち馬の対数損失：{metrics["winner_logloss"]}', '',
              f'予想保存：{record["saved_at"]} → 結果取得：{fetched_at}',
              f'[JRA公式結果]({args.result_url})', '',
              '予想原本のハッシュを照合前後で確認。着順は予想・特徴量へ戻していません。']
    (out / 'comparison.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    verify_saved(directory)
    print(json.dumps(metrics, ensure_ascii=False))


if __name__ == '__main__':
    main()
