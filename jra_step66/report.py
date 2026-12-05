"""Formal Ver.1.0 output with explicit missing values and mobile HTML."""
import html


def evidence(row):
    last = '未収録' if row.last_finish != row.last_finish else f'{row.last_finish:g}着'
    return (f'収録履歴{int(row.horse_starts)}走・前走{last}・'
            f'騎手履歴{int(row.jockey_starts)}走・調教師履歴{int(row.trainer_starts)}走')


def concern(row):
    notes = []
    if row.horse_starts == 0:
        notes.append('馬の過去成績未収録')
    if row.jockey_starts == 0 or row.trainer_starts == 0:
        notes.append('関係者の履歴未収録')
    notes.append('勝率未校正')
    return '／'.join(notes)


def render(predictions, meta, audit, excluded):
    p = predictions
    first = p.iloc[0]
    title = f'{meta["race_date"]} {meta["course"]}{meta["race_number"]}R — {meta["race_name"]}'
    status = '発走前記録済' if audit['mode'] == 'live' else '参考回顧・終了後の再現動作確認'
    picks = ' ／ '.join(f'{r.mark} {int(r.horseNumber)} {r.horse}' for r in p.head(5).itertuples())
    limitations = audit['limitations']
    intro = [f'# {title}', '', f'**{status}**', '',
             f'{meta["scheduled_start_at"]}発走／{meta["surface"]}{meta["distance"]}m／{len(p)}頭／馬場：未取得', '',
             f'**{picks}**', '',
             '軸信頼度：判定保留／単勝信頼度：判定保留／自信度：未定義／波乱度：未算出／妙味：評価保留／勝負度：見送り', '',
             f'勝率は固定済み研究AIの出力を全頭合計100%に正規化した推定値です。確率校正は未採用。3着以内確率とは別です。合計：{p.win_probability.sum():.12%}。', '',
             '|順位|印|馬番|馬名|AI勝率|3着以内確率|単勝オッズ|期待値|総合評価|主な根拠|懸念点|',
             '|---:|:---:|---:|---|---:|---|---|---|---|---|---|']
    cards = []
    for r in p.itertuples():
        ev, con = evidence(r), concern(r)
        intro.append(f'|{r.rank}|{r.mark}|{r.horseNumber}|{r.horse}|{r.win_probability:.2%}|未算出|未取得|未算出|AI評価{r.rank}位|{ev}|{con}|')
        cards.append(f'<article><div class="rank">{r.rank}位 {html.escape(r.mark)}</div><h2>{r.horseNumber} {html.escape(r.horse)}</h2><div class="prob">{r.win_probability:.2%}<small> 推定勝率・未校正</small></div><p>{html.escape(ev)}</p><p class="muted">{html.escape(con)}</p></article>')
    intro += ['', '根拠欄はモデルへ入力した確認可能な履歴です。個別の順位への寄与度や因果説明は未算出です。履歴0件は「未収録」であり、観測した0勝とは区別します。', '',
              '## 本命馬の詳細', '',
              f'- 能力：確認済み — 固定AI評価1位、推定勝率{first.win_probability:.2%}。',
              f'- 前走内容：' + ('情報不足 — 履歴未収録。' if first.last_finish != first.last_finish else f'確認済み — 収録した前走着順{first.last_finish:g}着。走行内容は未評価。'),
              '- 再現性：情報不足 — 独立した安定性指標は未実装。',
              '- 距離適性：情報不足 — 距離は入力済み。個別の距離適性評価は未算出。',
              f'- 競馬場適性：確認済み — 同競馬場の収録履歴{int(first.course_starts)}走。適性判定は未算出。',
              f'- 芝・ダート適性：確認済み — 同馬場種別の収録履歴{int(first.surface_starts)}走。適性判定は未算出。',
              '- 馬場適性：情報不足 — 当日の良・重等は入力していません。',
              '- 調教：情報不足 — 未取得。', '- 展開：情報不足 — 未算出。',
              f'- 不安要素：{concern(first)}。研究データには未照合・表記揺れがあります。', '',
              '## タイプ・券種', '',
              f'本線：◎{first.horse}。相手候補：' + '、'.join(p.iloc[1:3].horse) + '。保険としての安定性評価は未算出。穴：人気比較がないため保留。', '',
              '単勝／複勝／馬連／ワイド／三連複／三連単：すべて見送り。対応確率・校正・取得時点オッズ・資金配分の検証が未完了です。', '',
              '## 取消・除外', '']
    intro += [f'- {r.horseNumber} {r.horse}: {r.status}' for r in excluded.itertuples()] or ['取得した出馬表に取消・除外の表示なし。']
    intro += ['', '## データと限界', ''] + ['- ' + s for s in limitations]
    intro += ['', f'情報源：[スポーツナビ出馬表]({meta["input_source"]})',
              f'取得：{meta["input_fetched_at"]}／掲載更新：{meta.get("source_updated_at") or "未取得"}',
              f'予想保存：{audit["predicted_at"]}／モデル：{audit["model_version"]}',
              f'モデルSHA256：`{audit["model_sha256"]}`', '',
              '結果はこの予想原本と別ファイルで照合します。過去の開発成績は実戦成績として表示しません。', '']
    markdown = '\n'.join(intro)
    document = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>''' + html.escape(title) + '''</title><style>
body{font:16px/1.65 system-ui,sans-serif;background:#f1f5f4;color:#172f29;max-width:850px;margin:auto;padding:18px}h1{font-size:1.5rem}h2{font-size:1.2rem;margin:.2em 0}.badge{background:#163f33;color:white;padding:10px;border-radius:8px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}article{background:white;padding:16px;border:1px solid #d5e2dc;border-radius:12px}.rank{color:#466354}.prob{font-size:1.7rem;font-weight:bold}small,.muted{font-size:.85rem;color:#576b63}a{color:#145a83}footer{overflow-wrap:anywhere;font-size:.85rem}li{margin:.5em 0}
</style><h1>''' + html.escape(title) + '</h1><p class="badge">' + html.escape(status) + '</p><p>' + html.escape(picks) + '</p><p>3着以内確率・信頼度・調教・展開：未算出。妙味：保留。勝負度：見送り。</p><div class="grid">' + ''.join(cards) + '</div><h2>データと限界</h2><ul>' + ''.join('<li>' + html.escape(s) + '</li>' for s in limitations) + '</ul><footer><p>取得 ' + html.escape(meta['input_fetched_at']) + ' ／ 予想保存 ' + html.escape(audit['predicted_at']) + '</p><p>モデルSHA256 ' + audit['model_sha256'] + '</p><a href="forecast.md">正式フォーマット全文</a> · <a href="predictions.csv">全頭CSV</a></footer></html>'
    return markdown, document
