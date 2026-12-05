"""Validate a saved entry snapshot, with hash and parser round-trip checks."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

if __package__ in [None, '']:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jra_step66.core import load_bundle, validate_entries
from jra_step66.source import parse_entries, sha256


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--entries', required=True)
    parser.add_argument('--source-metadata', required=True)
    parser.add_argument('--source-html', required=True)
    parser.add_argument('--model-dir', default='jra_step64')
    parser.add_argument('--historical-smoke', action='store_true')
    args = parser.parse_args()
    _, _, manifest = load_bundle(args.model_dir)
    meta = json.loads(Path(args.source_metadata).read_text())
    body = Path(args.source_html).read_bytes()
    if sha256(body) != meta['raw_sha256']:
        raise ValueError('Source hash mismatch')
    original, parsed_meta = parse_entries(body, meta['input_source'], meta['input_fetched_at'],
                                         meta['race_date'], meta['course'], meta['race_number'])
    if parsed_meta != meta:
        raise ValueError('Source metadata differs from saved source')
    entries = pd.read_csv(args.entries, keep_default_na=False)
    pd.testing.assert_frame_equal(entries, original, check_dtype=False)
    active, excluded = validate_entries(entries, meta, manifest, 'historical_smoke' if args.historical_smoke else 'live')
    print(json.dumps(dict(status='passed', runners=len(active), excluded=len(excluded)), ensure_ascii=False))


if __name__ == '__main__':
    main()
