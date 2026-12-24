from datetime import UTC, datetime, timedelta

import pandas as pd

from agent.decide import AGENT, ANALYTICS
from app import data
from ingest.prices import SCHEMA

OPENED = datetime(2026, 12, 25, 1, 0, tzinfo=UTC)
REPLAY = "2024-08-14_20261225T010000"


def sent(*rows):
    """Rows are (update number, seconds after the page opened, passed the checks)."""
    return pd.DataFrame(
        [(n, OPENED + timedelta(seconds=s), checked) for n, s, checked in rows],
        columns=["event_number", "emitted_at", "is_checked"],
    )


def test_only_updates_sent_while_the_page_was_open_are_timed(conn):
    events = sent((1, -60, True), (2, 10, True), (3, 20, False))
    data.record_views(
        conn,
        REPLAY,
        data.newly_shown(events, data.views(conn, REPLAY), OPENED),
        OPENED + timedelta(seconds=40),
    )
    seen = data.views(conn, REPLAY)
    assert seen["event_number"].tolist() == [2]
    assert (seen["seen_at"] - seen["emitted_at"]).dt.total_seconds().tolist() == [30]
    assert data.newly_shown(events, seen, OPENED).empty


def test_an_update_that_never_appears_counts_as_a_miss(conn):
    events = sent((1, 0, True), (2, 10, False), (3, 390, False))
    seen = events.head(1).assign(seen_at=OPENED + timedelta(seconds=20))
    summary = data.delay_summary(events, seen, OPENED, OPENED + timedelta(seconds=400))
    assert (summary["timed"], summary["overdue"], summary["share"]) == (2, 1, 0.5)
    assert summary["median"] == 20


def test_no_delay_is_claimed_before_anything_is_timed(conn):
    seen = data.views(conn, REPLAY)
    assert data.delay_summary(sent((1, -60, True)), seen, OPENED, OPENED) is None


def test_a_request_can_be_answered_only_once(conn):
    conn.cursor().execute(
        f"INSERT INTO {AGENT}.GENERATOR_REQUESTS (REQUEST_ID, DECISION_ID, SITE_ID, "
        "ESTIMATED_SAVING_PER_HOUR, STATUS, CREATED_AT) "
        "SELECT 'r1', 'd1', 'S01', 210, 'PENDING', SYSDATE()"
    )
    assert data.review_request(conn, "r1", approve=True, reviewer="Reviewer")
    assert not data.review_request(conn, "r1", approve=False, reviewer="Someone else")
    answered = conn.query(f"SELECT STATUS, REVIEWED_BY FROM {AGENT}.GENERATOR_REQUESTS")
    assert answered == [("APPROVED", "Reviewer")]


def test_missing_tables_are_reported_as_not_built(conn):
    assert data.row_count(conn, f"{ANALYTICS}.FCT_LIVE_PRICES") is None
    assert data.row_count(conn, f"{SCHEMA}.DISPATCH_PRICES") == 0


def test_last_load_ignores_files_the_source_does_not_have(conn):
    conn.cursor().execute(
        f"INSERT INTO {SCHEMA}.PRICE_FILE_LOADS VALUES "
        "('a', '2026-07-01', 'LOADED', 'e', 10, '2026-07-02 20:00:00Z'), "
        "('b', '2026-07-02', 'MISSING', NULL, NULL, '2026-07-02 20:00:00Z')"
    )
    load = data.last_load(conn)
    assert (load["files"], load["missing_files"]) == (1, 1)
    assert str(load["newest_day"])[:10] == "2026-07-01"
    assert load["loaded_at"] == pd.Timestamp("2026-07-03 08:00")
