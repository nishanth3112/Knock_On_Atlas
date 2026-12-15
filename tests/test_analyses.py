import uuid
from datetime import UTC, datetime

import psycopg

from knock_on_atlas.db.migrate import migrate
from knock_on_atlas.workflow.analyses import latency, publish, run_costs

JOB = {"hub_cik": "0000037996", "accession": "0000037996-25-000238"}


def rows(db: psycopg.Connection, analysis_id: str) -> list[tuple[object, ...]]:
    return db.execute(
        "SELECT status, result, completed_at IS NOT NULL FROM analyses WHERE id = %s",
        (analysis_id,),
    ).fetchall()


def test_a_published_brief_is_never_published_again(db: psycopg.Connection) -> None:
    migrate(db)
    run = str(uuid.uuid4())
    assert publish(db, run, JOB, "paused")
    assert rows(db, run) == [("paused", None, False)]

    assert publish(db, run, JOB, "published", {"headline": "first"})
    # A redelivered job finishing the same run again changes nothing.
    assert not publish(db, run, JOB, "published", {"headline": "second"})
    assert not publish(db, run, JOB, "ended")
    assert rows(db, run) == [("published", {"headline": "first"}, True)]


def test_each_runs_spend_is_reported_with_its_jev_cost(db: psycopg.Connection) -> None:
    migrate(db)
    priced, unpriced = str(uuid.uuid4()), str(uuid.uuid4())
    usage = {"llm_calls": 6, "tool_calls": 9, "tokens": 1400}
    publish(db, priced, JOB, "published", {"usage": usage, "jev_input_tokens": 50_000})
    publish(db, unpriced, JOB, "ended")  # ended at triage: nothing stored
    costs = {r["id"]: r for r in run_costs(db, datetime(2000, 1, 1, tzinfo=UTC))}
    assert costs[priced]["chat_tokens"] == 1400 and costs[priced]["llm_calls"] == 6
    # 50,000 input tokens at $0.042 per million.
    assert costs[priced]["jev_usd"] == 0.0021 and costs[priced]["chat_usd"] == 0.0
    assert (
        costs[unpriced]["jev_input_tokens"] == 0 and costs[unpriced]["llm_calls"] == 0
    )


def started(
    db: psycopg.Connection,
    seconds: float,
    user_id: int | None = 1,
    paused_after: float | None = None,
) -> str:
    """A published run started through the API `seconds` before it was published,
    paused for a reviewer `paused_after` seconds after it started."""
    run = str(uuid.uuid4())
    db.execute(
        "INSERT INTO analyses"
        " (id, user_id, input, status, created_at, paused_at, completed_at)"
        " SELECT %s, %s, '{}', 'published', start, start + make_interval(secs => %s),"
        " now() FROM (SELECT now() - make_interval(secs => %s) AS start) s",
        (run, user_id, paused_after, seconds),
    )
    return run


def test_latency_splits_auto_published_from_reviewed_runs(
    db: psycopg.Connection,
) -> None:
    migrate(db)
    for seconds in range(1, 21):
        started(db, seconds)
    # Approved an hour later; the machine was done after 30 s.
    reviewed = started(db, 3600, paused_after=30)
    db.execute(
        "INSERT INTO human_reviews (analysis_id, reviewer_id, decision)"
        " VALUES (%s, 2, 'approved')",
        (reviewed,),
    )
    started(db, 9999, user_id=None)  # a CLI run, never queued: not counted
    publish(db, str(uuid.uuid4()), JOB, "paused")  # not finished: not counted

    result = latency(db, datetime(2000, 1, 1, tzinfo=UTC))
    auto = result["auto_published"]
    assert auto["n"] == 20 and auto["p50_s"] == 10.5
    assert auto["p95_s"] == 19.05
    # Too few reviewed runs for a p95.
    assert result["reviewed"] == {"n": 1, "p50_s": 30.0, "p95_s": None}


def test_latency_is_empty_before_any_runs(db: psycopg.Connection) -> None:
    migrate(db)
    empty = {"n": 0, "p50_s": None, "p95_s": None}
    assert latency(db, datetime(2000, 1, 1, tzinfo=UTC)) == {
        "auto_published": empty,
        "reviewed": empty,
    }


def test_pausing_records_when_the_brief_was_ready(db: psycopg.Connection) -> None:
    migrate(db)
    run = str(uuid.uuid4())
    publish(db, run, JOB, "paused")
    publish(db, run, JOB, "paused")  # a redelivered job doesn't move it
    query = "SELECT paused_at FROM analyses WHERE id = %s"
    first = db.execute(query, (run,)).fetchone()
    publish(db, run, JOB, "published", {"headline": "approved"})
    row = db.execute(
        "SELECT paused_at, completed_at FROM analyses WHERE id = %s", (run,)
    ).fetchone()
    assert first is not None and row is not None
    assert row[0] == first[0] and row[0] <= row[1]
