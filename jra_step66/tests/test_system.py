import copy
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from bs4 import BeautifulSoup

from jra_step66.compare import comparison, parse_official_result, verify_saved
from jra_step66.core import FEATURES, infer, load_bundle, make_features, validate_entries
from jra_step66.request import parse_request
from jra_step66.source import ENTRY_COLUMNS, parse_entries

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'jra_step66/verification/tokyo_20261129_05R'
RESULT = ROOT / 'jra_step66/verification/tokyo_20261129_05R_result'


@pytest.fixture(scope='module')
def bundle():
    return load_bundle(ROOT / 'jra_step64')


@pytest.fixture
def inputs():
    return pd.read_csv(FIXTURE / 'entries.csv'), json.loads((FIXTURE / 'source.json').read_text())


def test_frozen_model_outputs_and_original_record_remain_identical(bundle, inputs):
    blob, history, manifest = bundle
    entries, meta = inputs
    active, excluded = validate_entries(entries, meta, manifest, 'historical_smoke')
    output = infer(make_features(active, history, blob), blob).set_index('horseNumber').sort_index()
    original = pd.read_csv(FIXTURE / 'predictions.csv').set_index('horse_number').sort_index()
    np.testing.assert_allclose(output.win_probability, original.win_probability, rtol=0, atol=1e-14)
    np.testing.assert_array_equal(output['rank'], original['rank'])
    assert len(output) == 11 and not len(excluded)
    assert np.isclose(output.win_probability.sum(), 1)
    assert verify_saved(FIXTURE)['status'] == 'complete'


def test_result_columns_are_never_allowed(bundle, inputs):
    entries, meta = inputs
    for column in ['finish', 'win', 'top3', 'result_finish', 'odds', 'anything_unknown']:
        with pytest.raises(ValueError, match='allowlist'):
            validate_entries(entries.assign(**{column: 1}), meta, bundle[2], 'historical_smoke')


@pytest.mark.parametrize('change', ['duplicate', 'missing', 'fraction', 'nonfinite', 'negative', 'mixed_surface', 'wrong_race', 'wrong_count', 'unknown_status', 'other_course'])
def test_bad_entries_fail_closed(bundle, inputs, change):
    entries, meta = inputs
    if change == 'duplicate': entries.loc[1, 'horseNumber'] = entries.loc[0, 'horseNumber']
    elif change == 'missing': entries.loc[0, 'jockey'] = None
    elif change == 'fraction': entries['horseNumber'] = entries.horseNumber.astype(float); entries.loc[0, 'horseNumber'] = 1.5
    elif change == 'nonfinite': entries['distance'] = np.inf
    elif change == 'negative': entries.loc[0, 'horseNumber'] = -1
    elif change == 'mixed_surface': entries.loc[0, 'surface'] = '芝'
    elif change == 'wrong_race': meta['race_number'] = 6
    elif change == 'wrong_count': meta['declared_entry_count'] = 12
    elif change == 'unknown_status': entries.loc[0, 'status'] = 'unknown'
    elif change == 'other_course': entries['course'] = '中山'
    with pytest.raises(ValueError):
        validate_entries(entries, meta, bundle[2], 'historical_smoke')


def test_training_period_is_rejected_even_in_smoke_mode(bundle, inputs):
    entries, meta = inputs
    entries['date'] = meta['race_date'] = '2026-11-28'
    for mode in ['live', 'historical_smoke']:
        with pytest.raises(ValueError, match='training period'):
            validate_entries(entries, meta, bundle[2], mode)


def test_post_start_cannot_be_recorded_as_live(bundle, inputs):
    with pytest.raises(ValueError, match='発走後'):
        validate_entries(*inputs, bundle[2], 'live')


def test_start_and_fetch_timestamps_guards(bundle, inputs):
    entries, meta = inputs
    # Synthetic timestamps only to test the clock guard, never used for a real forecast.
    meta['input_fetched_at'] = '2026-11-29T11:00:00+09:00'
    meta['source_updated_at'] = '2026-11-29T10:59:00+09:00'
    validate_entries(entries, meta, bundle[2], 'live', now='2026-11-29T11:01:00+09:00')
    with pytest.raises(ValueError, match='15分'):
        validate_entries(entries, meta, bundle[2], 'live', now='2026-11-29T11:20:00+09:00')
    with pytest.raises(ValueError, match='future'):
        validate_entries(entries, meta, bundle[2], 'live', now='2026-11-29T10:59:00+09:00')
    entries['scheduled_start_at'] = meta['scheduled_start_at'] = '2026-11-29T11:25:00'
    with pytest.raises(ValueError, match='Timezone'):
        validate_entries(entries, meta, bundle[2], 'live', now='2026-11-29T11:01:00+09:00')


def test_same_day_and_future_results_cannot_change_features_or_predictions(bundle, inputs):
    blob, history, _ = bundle
    entries, _ = inputs
    expected = make_features(entries, history, blob)
    poison = entries.drop(columns=['status', 'scheduled_start_at']).copy()
    poison['date'] = pd.Timestamp('2026-11-29')
    poison['finish'] = 1
    future = poison.copy()
    future['date'] = pd.Timestamp('2027-01-01')
    future['finish'] = 18
    actual = make_features(entries, pd.concat([history, poison, future], ignore_index=True), blob)
    pd.testing.assert_frame_equal(expected[FEATURES], actual[FEATURES])
    pd.testing.assert_series_equal(infer(expected, blob).win_probability, infer(actual, blob).win_probability)


def test_missing_history_and_prior_day_statistics_have_known_values(bundle):
    blob, _, _ = bundle
    # Independent tiny history with same-day conflicting labels. Check hand-computed values.
    entries = pd.DataFrame([dict(date='2026-11-29', course='東京', race=5, surface='芝', distance=1600,
                                 horseNumber=1, horse='test horse', jockey='test jockey', trainer='test trainer',
                                 scheduled_start_at='2026-11-29T11:25:00+09:00', status='active'),
                            dict(date='2026-11-29', course='東京', race=5, surface='芝', distance=1600,
                                 horseNumber=2, horse='unseen', jockey='unseen jockey', trainer='unseen trainer',
                                 scheduled_start_at='2026-11-29T11:25:00+09:00', status='active')])
    hist = pd.concat([entries.iloc[:1].assign(date=pd.Timestamp('2026-11-27'), finish=1),
                      entries.iloc[:1].assign(date=pd.Timestamp('2026-11-28'), finish=4),
                      entries.iloc[:1].assign(date=pd.Timestamp('2026-11-29'), finish=18)], ignore_index=True)
    f = make_features(entries, hist, blob)
    assert f.iloc[0].horse_starts == 2
    assert f.iloc[0].last_finish == 4
    assert f.iloc[0].horse_winrate == 2/14
    assert f.iloc[0].horse_placerate == 4/14
    assert f.iloc[0].horse_meanfinish == 45/7
    assert f.iloc[1].horse_starts == 0
    assert pd.isna(f.iloc[1].last_finish)
    assert f.iloc[1].horse_winrate == 1/12


def test_cancellation_changes_field_and_removes_runner(bundle, inputs):
    blob, history, manifest = bundle
    entries, meta = inputs
    entries.loc[0, 'status'] = 'scratched'
    active, excluded = validate_entries(entries, meta, manifest, 'historical_smoke')
    f = make_features(active, history, blob)
    p = infer(f, blob)
    assert len(excluded) == 1 and len(p) == 10
    assert 1 not in set(p.horseNumber)
    assert f.field_size.eq(10).all() and np.isclose(p.win_probability.sum(), 1)


def test_parser_ignores_final_odds_weight_and_weather(inputs):
    entries, meta = inputs
    soup = BeautifulSoup((FIXTURE / 'source.html').read_bytes(), 'html.parser')
    for node in soup.select('td.hr-table__data--odds, .hr-labelBaba, .hr-icon__tenki'):
        node.clear()
        node.append('999999 FINAL OUTCOME NOT AN INPUT')
    parsed, _ = parse_entries(str(soup).encode(), meta['input_source'], meta['input_fetched_at'], '2026-11-29', '東京', 5)
    pd.testing.assert_frame_equal(parsed, entries)


def test_source_wrong_date_or_incomplete_row_rejected(inputs):
    _, meta = inputs
    body = (FIXTURE / 'source.html').read_bytes()
    with pytest.raises(ValueError, match='mismatch'):
        parse_entries(body, meta['input_source'], meta['input_fetched_at'], '2026-11-30', '東京', 5)
    soup = BeautifulSoup(body, 'html.parser')
    soup.select_one('tbody[data-denma-sort-body] td').decompose()
    with pytest.raises(ValueError, match='Incomplete'):
        parse_entries(str(soup).encode(), meta['input_source'], meta['input_fetched_at'], '2026-11-29', '東京', 5)


def test_source_missing_entire_runner_is_rejected(inputs):
    _, meta = inputs
    soup = BeautifulSoup((FIXTURE / 'source.html').read_bytes(), 'html.parser')
    soup.select_one('tbody[data-denma-sort-body] tr[data-uma-ban="5"]').decompose()
    with pytest.raises(ValueError, match='部分出馬表'):
        parse_entries(str(soup).encode(), meta['input_source'], meta['input_fetched_at'], '2026-11-29', '東京', 5)


def test_tampered_prediction_is_rejected_before_results(tmp_path):
    saved = tmp_path / 'saved'
    shutil.copytree(FIXTURE, saved)
    with (saved / 'predictions.csv').open('a') as f:
        f.write('altered after result')
    with pytest.raises(ValueError, match='changed'):
        verify_saved(saved)


def test_official_result_matching_and_wrong_race_guard(inputs):
    _, meta = inputs
    body = (RESULT / 'official_result.html').read_bytes()
    result = parse_official_result(body, meta)
    pred = pd.read_csv(FIXTURE / 'predictions.csv')
    joined, metrics = comparison(pred, result)
    assert metrics['top_pick_actual_finish'] == 3
    assert metrics['winning_horse_prediction_ranks'] == [4]
    assert not metrics['independent_accuracy_evidence']
    with pytest.raises(ValueError, match='numbers'):
        comparison(pred, result.iloc[:-1])
    meta['race_number'] = 6
    with pytest.raises(ValueError, match='another race'):
        parse_official_result(body, meta)


def test_dead_heat_is_flagged_not_scored_as_single_winner(inputs):
    _, meta = inputs
    result = parse_official_result((RESULT / 'official_result.html').read_bytes(), meta)
    result.loc[result.actual_finish.eq(2), 'actual_finish'] = 1
    _, metrics = comparison(pd.read_csv(FIXTURE / 'predictions.csv'), result)
    assert metrics['dead_heat'] and metrics['brier_per_horse'] is None


def test_request_parser_uses_japan_date_and_rejects_shell_text():
    assert parse_request('東京5Rを予想して', today='2026-12-05')['date'] == '2026-12-05'
    assert parse_request('[動作確認] 2026-11-29 東京5R')['historical_smoke']
    for bad in ['東京13R', '東京5R; echo hacked', '$(echo token)', '2026-02-31 東京5R']:
        with pytest.raises(ValueError):
            parse_request(bad)
