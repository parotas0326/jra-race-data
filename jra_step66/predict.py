"""python -m jra_step66.predict --date YYYY-MM-DD --course 東京 --race 5"""
import argparse
import json
import os
import platform
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

from .core import FEATURES, MODEL_VERSION, infer, load_bundle, make_features, validate_entries
from .report import concern, evidence, render
from .source import fetch, parse_entries, resolve_race, sha256, utc_now

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def run(args):
    mode = 'historical_smoke' if args.historical_smoke else 'live'
    if args.course != '東京':
        raise ValueError('現行の研究モデルは東京平地専用です。中山・京都・阪神は適用未検証のため停止します')
    pd.to_datetime(args.date, format='%Y-%m-%d', errors='raise')
    if not 1 <= args.race <= 12:
        raise ValueError('Race number must be 1..12')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)  # Every invocation gets a new immutable directory.
    events = []

    def event(name, **fields):
        value = dict(at=utc_now(), event=name, **fields)
        events.append(value)
        print(json.dumps(value, ensure_ascii=False), flush=True)

    try:
        blob, history, manifest = load_bundle(args.model_dir)
        event('model_loaded', model_sha256=manifest['hashes']['frozen_model.joblib'])
        url = args.entry_url or resolve_race(args.date, args.course, args.race)
        if args.source_html:
            if mode != 'historical_smoke' or not args.source_metadata:
                raise ValueError('Local snapshots require historical mode and original source metadata')
            source_meta = json.loads(Path(args.source_metadata).read_text())
            body = Path(args.source_html).read_bytes()
            if source_meta['raw_sha256'] != sha256(body) or source_meta['input_source'] != url:
                raise ValueError('Replay source hash/URL mismatch')
            fetched_at = source_meta['input_fetched_at']
        else:
            body, fetched_at = fetch(url)
        entries, meta = parse_entries(body, url, fetched_at, args.date, args.course, args.race)
        active, excluded = validate_entries(entries, meta, manifest, mode)
        (out / 'source.html').write_bytes(body)
        write_json(out / 'source.json', meta)
        entries.to_csv(out / 'entries.csv', index=False, encoding='utf-8-sig')
        excluded.to_csv(out / 'excluded.csv', index=False, encoding='utf-8-sig')
        event('entries_validated', active=len(active), excluded=len(excluded), source_sha256=meta['raw_sha256'])
        features = make_features(active, history, blob)
        features.to_csv(out / 'features.csv', index=False, encoding='utf-8-sig')
        predictions = infer(features, blob)
        predicted_at = utc_now()
        limitations = [
            '東京平地向けのSTEP55系共通モデルをSTEP64で固定。モデルの再学習・変更はしていません。',
            '勝率は未校正のモデルスコアを全頭合計100%に正規化。STEP63の温度補正は正式採用していません。',
            '3着以内確率・信頼度・波乱度・調教・展開・期待値は未算出。オッズは使用していません。',
            f'履歴の最終収録日は{manifest["source_max_date"]}。自動更新は未実装で、それ以降の過去走は未反映です。',
            '過去データは暫定統合版で全着順の公式照合は未完了。騎手・調教師名の空白表記も元モデルどおりで、履歴が分かれる場合があります。',
            '履歴がない項目は既存モデルの平滑化定数と欠損処理をそのまま使用。実績や未知データを推測で追加していません。',
            '根拠は入力履歴の表示です。特徴量ごとの予測への寄与度は未算出です。',
        ]
        if mode == 'historical_smoke':
            limitations.insert(0, '終了後に取得した出馬表のため、発走前の公表内容・取消・騎手変更の時点は完全再現できません。着順・最終オッズ・当日馬場情報は推論から除外しています。')
            limitations.insert(1, '動作確認であり実戦予想実績・独立した精度検証ではありません。モデル学習終了日より後のレースですが、作業開始後に対象を選んでいます。')
        audit = dict(mode=mode, prediction_status='pre_race_recorded' if mode == 'live' else 'retrospective_smoke',
                     predicted_at=predicted_at, model_version=MODEL_VERSION,
                     model_sha256=manifest['hashes']['frozen_model.joblib'],
                     history_sha256=manifest['hashes']['history_snapshot.csv.gz'],
                     training_last_date=manifest['training_last_date'], history_source_max_date=manifest['source_max_date'],
                     history_strictly_before=args.date, same_day_results_excluded=True,
                     calibrated=False, temperature_applied=False, top3_model_available=False,
                     probability_sum=float(predictions.win_probability.sum()), active_runners=len(predictions),
                     features=FEATURES, limitations=limitations,
                     versions=dict(python=platform.python_version(), numpy=np.__version__, pandas=pd.__version__,
                                   sklearn=sklearn.__version__, joblib=joblib.__version__),
                     github_run_id=os.getenv('GITHUB_RUN_ID'), github_commit=os.getenv('GITHUB_SHA'))
        machine = predictions.copy()
        machine['race_id'] = meta['race_id']
        machine['race_date'] = args.date
        machine['race_number'] = args.race
        machine['horse_number'] = machine.horseNumber
        machine['horse_name'] = machine.horse
        for key in ['predicted_at', 'model_version', 'model_sha256', 'prediction_status']:
            machine[key] = audit[key]
        for key in ['input_source', 'input_fetched_at']:
            machine[key] = meta[key]
        for key in ['top3_probability', 'odds_win', 'expected_value_win']:
            machine[key] = np.nan
        machine['evidence_status'] = 'AI実測・収録履歴のみ'
        machine['notes'] = [concern(r) for r in machine.itertuples()]
        machine['evidence'] = [evidence(r) for r in machine.itertuples()]
        cols = ['race_id', 'race_date', 'course', 'race_number', 'scheduled_start_at', 'predicted_at',
                'model_version', 'model_sha256', 'input_source', 'input_fetched_at', 'prediction_status',
                'horse_number', 'horse_name', 'rank', 'mark', 'win_probability', 'top3_probability',
                'odds_win', 'expected_value_win', 'evidence_status', 'notes', 'evidence', 'model_score']
        machine[cols].to_csv(out / 'predictions.csv', index=False, encoding='utf-8-sig')
        markdown, document = render(predictions, meta, audit, excluded)
        (out / 'forecast.md').write_text(markdown, encoding='utf-8')
        (out / 'forecast.html').write_text(document, encoding='utf-8')
        event('inference_complete', runners=len(predictions), probability_sum=audit['probability_sum'])
        # Check again immediately before sealing; a long fetch/inference may cross start time.
        validate_entries(entries, meta, manifest, mode)
        write_json(out / 'audit.json', audit)
        write_json(out / 'events.json', events)
        hashes = {p.name: sha256(p.read_bytes()) for p in sorted(out.iterdir()) if p.is_file()}
        saved_at = utc_now()
        if mode == 'live' and pd.Timestamp(saved_at) >= pd.Timestamp(meta['scheduled_start_at']):
            raise ValueError('Start time crossed before saving prediction')
        write_json(out / 'prediction_record.json', dict(saved_at=saved_at, status='complete',
                                                      prediction_status=audit['prediction_status'], files=hashes))
        event('prediction_saved', directory=str(out), prediction_sha256=hashes['predictions.csv'])
        return out
    except Exception as exc:
        event('failed', error=str(exc))
        write_json(out / 'failure.json', dict(events=events, error=str(exc)))
        raise


def main():
    parser = argparse.ArgumentParser(description='研究AIによる東京平地予想')
    parser.add_argument('--date', required=True)
    parser.add_argument('--course', default='東京')
    parser.add_argument('--race', type=int, required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--model-dir', default=str(ROOT / 'jra_step64'))
    parser.add_argument('--entry-url')
    parser.add_argument('--historical-smoke', action='store_true')
    parser.add_argument('--source-html')
    parser.add_argument('--source-metadata')
    args = parser.parse_args()
    run(args)


if __name__ == '__main__':
    main()
