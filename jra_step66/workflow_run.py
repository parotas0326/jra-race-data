"""Run validated structured inputs without interpolating them into shell code."""
import argparse
import json
from pathlib import Path

from .predict import ROOT, run

request = json.loads(Path('request.json').read_text())
request.update(model_dir=str(ROOT / 'jra_step64'), entry_url=None, source_html=None, source_metadata=None)
run(argparse.Namespace(**request))
