"""Append a sealed forecast to the checked-out branch; refuse overwrite/races."""
import json
import os
import subprocess
from pathlib import Path

from .compare import verify_saved


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def main():
    request = json.loads(Path('request.json').read_text())
    out = Path(request['out'])
    if out.is_absolute() or '..' in out.parts or out.parts[0] != 'predictions':
        raise ValueError('Invalid prediction output path')
    record = verify_saved(out)
    if record['prediction_status'] == 'pre_race_recorded':
        # Late publication stays visible as a limitation; cannot establish a timely external record.
        import pandas as pd
        from .source import utc_now
        source = json.loads((out / 'source.json').read_text())
        if pd.Timestamp(utc_now()) >= pd.Timestamp(source['scheduled_start_at']):
            raise ValueError('発走前の外部保存に間に合いませんでした。artifactは残しますが実戦記録は未成立です')
    branch = git('branch', '--show-current')
    if not branch:
        raise ValueError('Detached checkout: cannot choose a publication branch')
    # Never stage other repository changes or force-push.
    if git('ls-files', '--', str(out)):
        raise ValueError('Refusing to overwrite an already committed forecast')
    git('config', 'user.name', 'github-actions[bot]')
    git('config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com')
    git('add', '--', str(out))
    git('commit', '-m', f'Record {record["prediction_status"]} forecast {os.environ["GITHUB_RUN_ID"]}')
    # Fail clearly if branch moved; artifact retains the original record. No automatic conflict edits.
    git('push', 'origin', 'HEAD:' + branch)
    print('Forecast saved at ' + git('rev-parse', 'HEAD'))


if __name__ == '__main__':
    main()
