"""Frozen inference; no fitting, calibration selection, or outcome ingestion."""
import json
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.exceptions import InconsistentVersionWarning

from .source import ENTRY_COLUMNS, sha256, utc_now

FEATURES = ['distance', 'race', 'horseNumber', 'field_size', 'surface_code', 'course_code', 'last_finish']
for _entity in ['horse', 'jockey', 'trainer']:
    FEATURES += [_entity + suffix for suffix in ['_starts', '_winrate', '_placerate', '_meanfinish']]
FEATURES += ['surface_starts', 'surface_placerate', 'course_starts', 'course_placerate']
MODEL_VERSION = 'STEP64-frozen-STEP55-common-raw-v1'


def load_bundle(directory):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text())
    for name in ['frozen_model.joblib', 'history_snapshot.csv.gz']:
        if sha256((directory / name).read_bytes()) != manifest['hashes'][name]:
            raise ValueError('Frozen file hash mismatch: ' + name)
    # joblib is trusted only after checking the research manifest; never load uploads.
    with warnings.catch_warnings():
        warnings.simplefilter('error', InconsistentVersionWarning)
        blob = joblib.load(directory / 'frozen_model.joblib')
    if blob['features'] != FEATURES or manifest['features'] != FEATURES:
        raise ValueError('Feature contract differs from STEP55')
    if list(blob['model'].feature_names_in_) != FEATURES:
        raise ValueError('Model feature order mismatch')
    if blob['training_last_date'] != manifest['training_last_date']:
        raise ValueError('Training cutoff mismatch')
    params = blob['model'].get_params()
    expected = dict(max_iter=160, max_leaf_nodes=12, learning_rate=.055,
                    l2_regularization=8, min_samples_leaf=80, random_state=42)
    if any(params[k] != v for k, v in expected.items()):
        raise ValueError('Model differs from STEP55 parameters')
    history = pd.read_csv(directory / 'history_snapshot.csv.gz')
    history['date'] = pd.to_datetime(history.date, errors='raise').dt.normalize()
    if str(history.date.max().date()) != manifest['source_max_date']:
        raise ValueError('History cutoff mismatch')
    if history.duplicated(['date', 'course', 'race', 'horseNumber']).any():
        raise ValueError('Duplicate history runner')
    if not history.surface.isin(['芝', 'ダート']).all():
        raise ValueError('Unknown historical surface')
    if sorted(history.course.unique()) != blob['course_categories']:
        raise ValueError('Course encoding mismatch')
    return blob, history, manifest


def validate_entries(entries, meta, manifest, mode, now=None):
    if mode not in ['live', 'historical_smoke']:
        raise ValueError('Invalid mode')
    now = pd.Timestamp(now or utc_now())
    if now.tzinfo is None:
        raise ValueError('Timezone required')
    if set(entries.columns) != set(ENTRY_COLUMNS):
        raise ValueError('Only entry allowlist columns permitted; result/unknown columns prohibited')
    x = entries.copy()
    if x.empty or len(x) != int(meta['declared_entry_count']):
        raise ValueError('Incomplete entry count')
    if not x.status.isin(['active', 'scratched', 'excluded']).all():
        raise ValueError('Unknown runner status')
    required = [c for c in ENTRY_COLUMNS if c not in ['horse', 'jockey', 'trainer']]
    if x[required].isna().any().any():
        raise ValueError('Missing entry metadata')
    for column in ['horse', 'jockey', 'trainer']:
        active_values = x.loc[x.status.eq('active'), column]
        if active_values.isna().any() or active_values.astype(str).str.strip().eq('').any():
            raise ValueError('Missing active runner identity: ' + column)
    for column, lower, upper in [('race', 1, 12), ('horseNumber', 1, 18), ('distance', 800, 4000)]:
        value = pd.to_numeric(x[column], errors='raise')
        if not np.isfinite(value).all() or (value % 1 != 0).any() or not value.between(lower, upper).all():
            raise ValueError('Invalid integer field: ' + column)
        x[column] = value.astype(int)
    if not x.course.eq('東京').all():
        raise ValueError('現行の固定モデルは東京平地専用です。他場は未検証です')
    if not x.surface.isin(['芝', 'ダート']).all():
        raise ValueError('Unknown surface')
    for col in ['date', 'course', 'race', 'distance', 'surface', 'scheduled_start_at']:
        if x[col].nunique() != 1:
            raise ValueError('One consistent race per run: ' + col)
    if x.horseNumber.duplicated().any() or x.horse.duplicated().any():
        raise ValueError('Duplicate runner')
    expected = {'date': meta['race_date'], 'course': meta['course'], 'race': meta['race_number'],
                'surface': meta['surface'], 'distance': meta['distance'],
                'scheduled_start_at': meta['scheduled_start_at']}
    if any(x.iloc[0][k] != v for k, v in expected.items()):
        raise ValueError('Entry/source metadata mismatch')
    race_date = pd.Timestamp(x.date.iloc[0])
    if race_date.tzinfo is not None or race_date != race_date.normalize():
        raise ValueError('Race date must be YYYY-MM-DD')
    if race_date <= pd.Timestamp(manifest['training_last_date']):
        raise ValueError('Target race is within model training period; smoke mode does not bypass leakage guard')
    start = pd.Timestamp(x.scheduled_start_at.iloc[0])
    fetched = pd.Timestamp(meta['input_fetched_at'])
    if start.tzinfo is None or fetched.tzinfo is None:
        raise ValueError('Timezone missing from source/start time')
    if start.tz_convert('Asia/Tokyo').date() != race_date.date():
        raise ValueError('Japanese race date/start mismatch')
    if fetched > now:
        raise ValueError('Source fetch timestamp is in the future')
    if mode == 'live':
        if start <= now or fetched >= start:
            raise ValueError('発走後の予想を発走前記録として保存できません')
        if now - fetched > pd.Timedelta(minutes=15):
            raise ValueError('出馬表の取得から15分以上経過しています。再取得が必要です')
        updated = meta.get('source_updated_at')
        if updated and pd.Timestamp(updated) > now:
            raise ValueError('Invalid source update timestamp')
    elif start > now:
        raise ValueError('Historical smoke mode requires a completed race')
    active = x[x.status.eq('active')].copy()
    if len(active) < 2:
        raise ValueError('Not enough active runners')
    return active, x[x.status.ne('active')].copy()


def make_features(entries, history, blob):
    """Exact STEP65 formulas, independently checked against STEP55 daily aggregates."""
    date = pd.Timestamp(entries.date.iloc[0])
    hist = history[history.date < date].copy()  # Excludes ALL same-day races.
    hist['finish'] = pd.to_numeric(hist.finish, errors='coerce')
    hist = hist[hist.finish.notna()].copy()
    hist['win'] = (hist.finish == 1).astype(int)
    hist['top3'] = (hist.finish <= 3).astype(int)
    x = entries.copy()
    for entity in ['horse', 'jockey', 'trainer']:
        agg = hist.groupby(entity).agg(n=('win', 'size'), wins=('win', 'sum'),
                                       places=('top3', 'sum'), finish_sum=('finish', 'sum'))
        agg = agg.reindex(x[entity]).fillna(0)
        n = agg.n.to_numpy()
        x[entity + '_starts'] = n
        # Established Bayesian smoothing priors, not invented missing observations.
        x[entity + '_winrate'] = (agg.wins.to_numpy() + 1) / (n + 12)
        x[entity + '_placerate'] = (agg.places.to_numpy() + 3) / (n + 12)
        x[entity + '_meanfinish'] = (agg.finish_sum.to_numpy() + 40) / (n + 5)
    for key, tag in [(['horse', 'surface'], 'surface'), (['horse', 'course'], 'course')]:
        agg = hist.groupby(key).agg(n=('win', 'size'), places=('top3', 'sum'))
        z = agg.reindex(pd.MultiIndex.from_frame(x[key])).fillna(0)
        n = z.n.to_numpy()
        x[tag + '_starts'] = n
        x[tag + '_placerate'] = (z.places.to_numpy() + 3) / (n + 12)
    last = hist.groupby(['horse', 'date'], as_index=False).finish.mean().sort_values(['horse', 'date']).groupby('horse').tail(1).set_index('horse').finish
    x['last_finish'] = x.horse.map(last)
    x['field_size'] = len(x)
    x['surface_code'] = (x.surface == '芝').astype(int)
    x['course_code'] = x.course.map({v: i for i, v in enumerate(blob['course_categories'])})
    if x.course_code.isna().any():
        raise ValueError('Unknown model course category')
    return x


def infer(features, blob):
    classes = list(blob['model'].classes_)
    scores = blob['model'].predict_proba(features[FEATURES].fillna(-1))[:, classes.index(1)]
    if not np.isfinite(scores).all() or (scores < 0).any() or scores.sum() <= 0:
        raise ValueError('Invalid model scores')
    out = features.copy()
    out['model_score'] = scores
    out['win_probability'] = scores / scores.sum()
    if not np.isclose(out.win_probability.sum(), 1, atol=1e-12):
        raise ValueError('Probability sum is not 1')
    out = out.sort_values(['win_probability', 'horseNumber'], ascending=[False, True]).reset_index(drop=True)
    out['rank'] = np.arange(1, len(out) + 1)
    out['mark'] = out['rank'].map({1: '◎', 2: '○', 3: '▲', 4: '△', 5: '△'}).fillna('')
    # Temperature 0.9125 is a research candidate, NEVER the official output here.
    return out
