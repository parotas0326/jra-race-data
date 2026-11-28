# STEP46 — 612レース収集プログラム v2

## 実施
- STEP45の612件を対象に、`race_key`方式の収集プログラムを作成。
- `race_id`は空欄で保持し、公式IDを推測しない。
- 着順表から馬ごとの結果を収集。距離、馬場状態、レース名もページ記載に基づいて抽出。
- 芝・ダートはページから明示的に取得できない場合、空欄（障害レースは「障害」）として残す。
- 同着の複数1着をそのまま保存。取消・中止は数値着順ではないため現在の収集対象外であり、後続監査が必要。
- 1レースごとにログを書き込み、失敗したページは`error`として記録。
- Python構文検査と612件のキー重複検査を通過。

## 未実施
- GitHubへのアップロードとGitHub Actions実行は未実施。
- 612件の結果取得、JRA公式照合、旧モデル再学習は未実施。

## iPhoneでの実行
GitHubの `parotas0326/jra-race-data` に `bulk_fetch_v2.py` と `manifest_612.csv` をアップロードし、`.github/workflows/collect_612.yml` を同じパスで作成。Actions → Collect 612 JRA Races → Run workflow。完了後、Artifactsから`jra-results-612`をダウンロードして、このチャットに添付。

## 注意
- GitHub Actionsが利用可能なことと収集先サイトの利用規約を確認すること。
- 既存の`bulk_fetch.py`と`collect.yml`は変更不要。
