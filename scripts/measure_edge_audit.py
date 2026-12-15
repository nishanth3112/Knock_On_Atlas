"""Edge precision from a hand-labelled audit CSV (see sample_edge_audit.py).

Precision = rows labelled `correct` / labelled rows, overall and per stratum.
Writes evals/reports/edge_audit_<UTC timestamp>.json.

Usage: uv run python scripts/measure_edge_audit.py evals/edge_audit/<file>.csv
"""

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path

from knock_on_atlas.graph_store.review import audit_precision

REPORTS = Path("evals/reports")

parser = argparse.ArgumentParser()
parser.add_argument("audit_csv", type=Path)
source = parser.parse_args().audit_csv

with source.open(newline="") as f:
    result = audit_precision(list(csv.DictReader(f)))
built_at = datetime.now(UTC).strftime("%Y-%m-%dT%H%MZ")
REPORTS.mkdir(parents=True, exist_ok=True)
out = REPORTS / f"edge_audit_{built_at}.json"
out.write_text(
    json.dumps({"built_at": built_at, "source": str(source), **result}, indent=2) + "\n"
)
print(f"{result['labelled']} of {result['rows']} rows labelled -> {out}")
print(f"precision: {result['precision']}")
