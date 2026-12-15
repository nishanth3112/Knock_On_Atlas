"""Trigger -> brief: seconds from an analyst starting a published run (the API's
queued row) to its brief, p50 and p95 (p95 only from 20 runs).

The brief is ready when the run publishes or first pauses for a reviewer, so a
reviewer's wait isn't counted. Auto-published and reviewed runs are reported apart.
Writes evals/reports/latency_<UTC timestamp>.json.

Usage: uv run python scripts/measure_latency.py [--since 2026-12-01]
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from knock_on_atlas.config import get_settings
from knock_on_atlas.workflow.analyses import latency

REPORTS = Path("evals/reports")

parser = argparse.ArgumentParser()
parser.add_argument("--since", default="2000-01-01", help="UTC date, YYYY-MM-DD")
since = datetime.fromisoformat(parser.parse_args().since).replace(tzinfo=UTC)
with psycopg.connect(get_settings().database_url.get_secret_value()) as conn:
    result = latency(conn, since)

built_at = datetime.now(UTC).strftime("%Y-%m-%dT%H%MZ")
REPORTS.mkdir(parents=True, exist_ok=True)
out = REPORTS / f"latency_{built_at}.json"
out.write_text(
    json.dumps({"built_at": built_at, "since": since.isoformat(), **result}, indent=2)
    + "\n"
)
for name, stats in result.items():
    print(f"{name}: {stats}")
print(f"wrote {out}")
