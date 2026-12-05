# STEP66 — 研究AIを実レースの出馬表に接続

既存のSTEP64学習済みモデルを読み込み、出馬表からSTEP55と同じ23項目を作り、全頭の順位・推定勝率・入力履歴を保存します。新規学習や研究候補の正式採用はしていません。

## 確認済みの結果

- 2026年11月29日 東京5R、ダート1600m、新馬、11頭。
- モデルと履歴のSHA256は既存manifestと一致。ライブラリはモデル作成時のscikit-learn 1.8.0に固定。
- 元STEP65と予想順位は全頭一致。勝率の最大差は丸め誤差の1.11e-16。
- 本命8番クラウドレススカイ21.5153%。実際は3着。勝ち馬9番オプレンシアはAI4位、11.2529%。
- 予想保存：2026-12-05 19:12:50 日本時間。結果照合用取得：19:14:52。予想原本は変更していません。
- [全頭予想](verification/tokyo_20261129_05R/forecast.md)、[結果比較](verification/tokyo_20261129_05R_result/comparison.md)、[実行記録](verification/tokyo_20261129_05R/events.json)、[テスト結果](verification/test-results.xml)。

これは**終了後の再現動作確認**です。独立した精度検証・実戦成績ではありません。発走前に保存された出馬表はないため、当時の取消・騎手変更の時点まで完全に再現したとはいえません。終了後のオッズ・人気・着順・馬場状態は予測入力から除いています。JRA公式結果で全11頭の馬番・馬名・騎手・調教師・レース条件を照合しました。

## iPhoneから使う

GitHub反映とActions実行確認が済んだ後は、次のいずれかで使います。

1. ChatGPTで「2027-○月○日の東京5Rを予想して」と依頼。担当AIが下記の運用手順で処理します。
2. [GitHub Actions](https://github.com/parotas0326/jra-race-data/actions/workflows/prerace.yml) → **Run workflow** → `2027-○○-○○ 東京5R`を入力。過去レースの場合だけ再現動作確認をオンにします。

日付を省略すると日本時間の当日です。**東京平地のみ対応**です。東京の開催がない日、他の競馬場、出馬表未掲載、不足・不一致、発走後の通常予想は停止して理由を表示します。最低5分程度の余裕を持って依頼してください。公開時刻に間に合わない場合、発走前の実戦記録成立とは扱いません。

結果はActionsの実行詳細画面のSummaryに全頭表示します。`predictions/日付_東京_R_実行番号_試行番号/forecast.md`にも保存し、スマホで読めます。HTML・CSV・特徴量・出馬表の原本・検査記録はartifactにも90日保管されます。GitHubへの保存が失敗した場合はworkflowを失敗として表示し、artifactを残します。

## ChatGPT担当者の運用手順

1. このREADMEとAGENTS.mdを読み、日付（日本時間）・競馬場・Rを特定する。未定義の信頼度や3着以内確率を作らない。
2. ユーザーの許可がある範囲で、リポジトリ所有者としてGitHub issueを作成する。通常のタイトルは`[予想] YYYY-MM-DD 東京5R`。履歴動作確認は`[動作確認] YYYY-MM-DD 東京5R`。個人情報を本文へ書かない。公開リポジトリなので依頼と予想は公開される。
3. `issues: opened`を契機に予想が起動する。所有者以外のissueからは実行しない。設定変更・再接続は通常不要。
4. 該当Actions実行の成功を確認してから、保存された`predictions.csv`と`forecast.md`を読み、全頭予想をユーザーへ返す。ジョブを起動しただけで成功と報告しない。
5. 権限エラーが出たら、同じ再接続を繰り返さない。手元で同一プログラムを実行して保存し、GitHub未反映であることを明示する。最終の代替は上記Run workflowボタン1回。
6. 試行遅延や取消・変更の可能性を考慮し、取得・予想時刻を提示する。予想原本は書き換えず、必要なら新しい記録を作る。

## ローカル実行

```bash
python -m pip install -r jra_step66/requirements.txt
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m jra_step66.predict \
  --date YYYY-MM-DD --course 東京 --race 5 --out predictions/unique-run
```

日程ページから開催コードを取得し、出馬表の実際の日付・競馬場・Rを再照合します。開催回や開催日番号を推測していません。`--entry-url`は既知のスポーツナビ出馬表URLを直接使う場合のみ指定できます。

終了済みの2026-11-29東京5Rを再現するには`--historical-smoke`を追加します。学習終了日2026-11-28以前の対象は、このモードでも拒否します。保存済みHTMLを使うCIでは`--source-html`と`--source-metadata`を両方指定し、原本の照合値を検査します。

```bash
python -m pytest jra_step66/tests -q
python jra_step66/preflight.py \
  --entries jra_step66/verification/tokyo_20261129_05R/entries.csv \
  --source-metadata jra_step66/verification/tokyo_20261129_05R/source.json \
  --source-html jra_step66/verification/tokyo_20261129_05R/source.html \
  --historical-smoke
```

結果照合は別コマンドです。保存済み原本の照合値を検査した後にのみJRA結果を取得します。

```bash
python -m jra_step66.compare --prediction-dir predictions/unique-run \
  --result-url 'JRA公式accessS.htmlのURL' --out comparisons/unique-run
```

## 研究上の制約と未完成項目

- STEP55のモデル仕様を維持。STEP57〜60の追加特徴量・分離モデル・混合、STEP63の温度校正は不採用のままです。
- 保存されたモデルは2026-11-28までの東京26,583頭で学習済みです。STEP55の開発成績30.65%をこのモデルの実戦精度や個別勝率の根拠にはしません。
- 履歴は2026-11-28までで固定。**それ以降の過去成績の更新は未実装**です。将来の開催で使う場合は履歴の古さを必ず表示します。更新版を作る際は元snapshotを上書きせず、出典と時刻の監査を行う必要があります。
- 元履歴には騎手・調教師名の空白の揺れがあります。既存モデルとの一致を優先して、今回の入力処理で勝手に統合していません。専用IDへの移行は別研究です。
- 3着以内確率、校正済み勝率、オッズ・期待値、信頼度、自信度、馬場適性、調教、展開は未実装・未検証です。
- 全頭の根拠欄は入力履歴の表示です。モデルの個別寄与度による説明ではありません。
- 当日のレース結果は、早い時刻に確定したものでも履歴集計へ入れません。
- 取消は取得時点の表示から除外します。取得後の直前取消を自動追跡し続ける機能はありません。
- 公開サイトのHTML変更や取得制限では停止します。足りない情報を作って続行しません。
- 今回の添付・GitHubにはSTEP61〜63の全レポートはありません。再実験せず、STEP64 manifestと正式フォーマットから採否を引き継いでいます。
- GitHubへの反映・Actionsの実行結果は、承認後に別途確認します。ローカルの検証成功をGitHub上の成功とは呼びません。
