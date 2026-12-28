"""Every query the app runs. Times come back in New Zealand time."""

import json
from datetime import UTC, datetime, timedelta

import pandas as pd
from snowflake.connector.errors import ProgrammingError

from agent.decide import AGENT, ANALYTICS
from ingest.prices import SCHEMA

NOT_FOUND = {2003, 2043}  # Snowflake's codes for a missing or unreadable object.
DELAY_TARGET = timedelta(minutes=3)
TARGET_SHARE = 0.95

VOLUME_SQL = f"""SELECT
    COUNT(*)                                              AS raw_rows,
    COUNT(DISTINCT POINT_OF_CONNECTION, PUBLISH_DATETIME) AS distinct_prices,
    MIN(TRADING_DATE)                                     AS first_day,
    MAX(TRADING_DATE)                                     AS last_day
FROM {SCHEMA}.DISPATCH_PRICES"""


class NotReady(Exception):
    """A table does not exist yet, or this role cannot read it."""


def query(conn, sql: str, params: tuple = ()) -> pd.DataFrame:
    with conn.cursor() as cur:
        try:
            cur.execute(sql, params or None)
        except ProgrammingError as error:
            if error.errno in NOT_FOUND:
                raise NotReady(error.msg) from error
            raise
        return pd.DataFrame(cur.fetchall(), columns=[c[0].lower() for c in cur.description])


def numbers(df: pd.DataFrame, *columns: str) -> pd.DataFrame:
    """Snowflake returns decimals, which charts cannot draw."""
    return df.assign(**{c: pd.to_numeric(df[c]).astype(float) for c in columns})


def nz_time(values: pd.Series) -> pd.Series:
    """Times without a zone are UTC everywhere in this project."""
    return pd.to_datetime(values, utc=True).dt.tz_convert("Pacific/Auckland").dt.tz_localize(None)


def in_nz(df: pd.DataFrame, *columns: str) -> pd.DataFrame:
    return df.assign(**{c: nz_time(df[c]) for c in columns})


# Loads and checks


def last_load(conn) -> pd.Series:
    df = query(
        conn,
        f"""
        SELECT MAX(CHECKED_AT) AS loaded_at,
               MAX(IFF(STATUS = 'LOADED', TRADING_DATE, NULL)) AS newest_day,
               COUNT_IF(STATUS = 'LOADED') AS files,
               COUNT_IF(STATUS = 'MISSING') AS missing_files
        FROM {SCHEMA}.PRICE_FILE_LOADS
        """,
    )
    return in_nz(df, "loaded_at").iloc[0]


def volume(conn) -> pd.Series:
    return query(conn, VOLUME_SQL).iloc[0]


def row_count(conn, table: str) -> int | None:
    """Rows in a table, or None if it has not been built."""
    try:
        return int(query(conn, f"SELECT COUNT(*) AS n FROM {table}").iloc[0, 0])
    except NotReady:
        return None


def rejected_prices(conn) -> pd.DataFrame:
    df = query(
        conn,
        f"""
        SELECT 'Daily files' AS source, REJECTION_REASON, COUNT(*) AS records
        FROM {ANALYTICS}.QUARANTINE_PRICES GROUP BY REJECTION_REASON
        UNION ALL
        SELECT 'Replay', REJECTION_REASON, COUNT(*)
        FROM {ANALYTICS}.QUARANTINE_EVENTS GROUP BY REJECTION_REASON
        ORDER BY 1, 2
        """,
    )
    return numbers(df, "records")


def rejected_events(conn, replay_id: str | None = None) -> pd.DataFrame:
    """Rejected replay rows with their original values, newest first."""
    where, params = ("WHERE REPLAY_ID = %s", (replay_id,)) if replay_id else ("", ())
    df = query(
        conn,
        f"""
        SELECT REJECTION_REASON, POINT_OF_CONNECTION, PUBLISH_DATETIME,
               DOLLARS_PER_MEGAWATT_HOUR, REPLAY_ID, EVENT_NUMBER, EMITTED_AT
        FROM {ANALYTICS}.QUARANTINE_EVENTS {where}
        ORDER BY EMITTED_AT DESC, ROW_NUMBER_IN_EVENT LIMIT 100
        """,
        params,
    )
    return in_nz(df, "emitted_at")


# Live replay


def replays(conn) -> list[str]:
    df = query(
        conn,
        f"SELECT REPLAY_ID FROM {SCHEMA}.PRICE_EVENTS "
        "GROUP BY REPLAY_ID ORDER BY MAX(EMITTED_AT) DESC",
    )
    return df["replay_id"].tolist()


def events(conn, replay_id: str) -> pd.DataFrame:
    """Every event sent in a replay, and whether its prices have passed the checks."""
    df = query(
        conn,
        f"""
        WITH SENT AS (
            SELECT EVENT_NUMBER, MIN(EMITTED_AT) AS EMITTED_AT
            FROM {SCHEMA}.PRICE_EVENTS WHERE REPLAY_ID = %s GROUP BY EVENT_NUMBER
        ),
        CHECKED AS (
            SELECT DISTINCT EVENT_NUMBER FROM {ANALYTICS}.FCT_LIVE_PRICES WHERE REPLAY_ID = %s
        )
        SELECT SENT.EVENT_NUMBER, SENT.EMITTED_AT, CHECKED.EVENT_NUMBER IS NOT NULL AS IS_CHECKED
        FROM SENT LEFT JOIN CHECKED ON CHECKED.EVENT_NUMBER = SENT.EVENT_NUMBER
        ORDER BY SENT.EVENT_NUMBER
        """,
        (replay_id, replay_id),
    )
    return df.assign(emitted_at=pd.to_datetime(df["emitted_at"], utc=True))


def live_sites(conn, replay_id: str) -> pd.DataFrame:
    df = query(
        conn,
        f"""
        SELECT SITE_ID, SITE_NAME, GRID_POINT, PRICE_TIME, PRICE, IS_SPIKE, SPIKE_MINUTES,
               SPIKE_PRICE, DIESEL_COST_PER_MWH, FUEL_HOURS_AVAILABLE
        FROM {ANALYTICS}.FCT_LIVE_SITE_STATUS WHERE REPLAY_ID = %s ORDER BY SITE_ID
        """,
        (replay_id,),
    )
    columns = ("price", "spike_minutes", "spike_price", "diesel_cost_per_mwh")
    return in_nz(numbers(df, *columns, "fuel_hours_available"), "price_time")


def live_prices(conn, replay_id: str, grid_point: str) -> pd.DataFrame:
    df = query(
        conn,
        f"""
        SELECT PUBLISHED_AT, PRICE FROM {ANALYTICS}.FCT_LIVE_PRICES
        WHERE REPLAY_ID = %s AND GRID_POINT = %s AND NOT IS_FORECAST_PRICE
        ORDER BY PUBLISHED_AT
        """,
        (replay_id, grid_point),
    )
    return in_nz(numbers(df, "price"), "published_at")


def views(conn, replay_id: str) -> pd.DataFrame:
    """When the app first showed each event it was open for."""
    df = query(
        conn,
        f"""
        SELECT EVENT_NUMBER, MIN(EMITTED_AT) AS EMITTED_AT, MIN(SEEN_AT) AS SEEN_AT
        FROM {AGENT}.APP_EVENT_VIEWS WHERE REPLAY_ID = %s
        GROUP BY EVENT_NUMBER ORDER BY EVENT_NUMBER
        """,
        (replay_id,),
    )
    for column in ("emitted_at", "seen_at"):
        df[column] = pd.to_datetime(df[column], utc=True)
    return df


def newly_shown(sent: pd.DataFrame, seen: pd.DataFrame, watching_since: datetime) -> pd.DataFrame:
    """Checked events to time now. Events sent before the page was open cannot be timed."""
    return sent[
        sent["is_checked"].astype(bool)
        & (sent["emitted_at"] >= watching_since)
        & ~sent["event_number"].isin(seen["event_number"])
    ]


def record_views(conn, replay_id: str, shown: pd.DataFrame, seen_at: datetime) -> None:
    if shown.empty:
        return
    rows = [
        (replay_id, int(e.event_number), utc_text(e.emitted_at), utc_text(seen_at))
        for e in shown.itertuples()
    ]
    with conn.cursor() as cur:
        cur.executemany(f"INSERT INTO {AGENT}.APP_EVENT_VIEWS VALUES (%s, %s, %s, %s)", rows)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")


def delay_summary(
    sent: pd.DataFrame, seen: pd.DataFrame, watching_since: datetime, now: datetime
) -> dict | None:
    """How long events took to appear. An event still missing after the target is a miss."""
    waiting = sent[
        (sent["emitted_at"] >= watching_since) & ~sent["event_number"].isin(seen["event_number"])
    ]
    overdue = int((now - waiting["emitted_at"] > DELAY_TARGET).sum())
    timed = len(seen) + overdue
    if not timed:
        return None
    delays = seen["seen_at"] - seen["emitted_at"]
    return {
        "timed": timed,
        "overdue": overdue,
        "share": float((delays <= DELAY_TARGET).sum()) / timed,
        "median": delays.median().total_seconds() if len(seen) else None,
        "longest": delays.max().total_seconds() if len(seen) else None,
    }


# Agent


def decisions(conn) -> pd.DataFrame:
    """Every decision with the request and refuel task it led to, newest first."""
    df = query(
        conn,
        f"""
        SELECT D.DECISION_ID, D.CREATED_AT, D.REPLAY_ID, S.SITE_NAME, D.PRICE_TIME, D.DECISION,
               D.DECIDED_BY, D.REASON, D.EVIDENCE, D.OUTCOME,
               R.STATUS, R.ESTIMATED_SAVING_PER_HOUR, R.REVIEWED_AT, R.REVIEWED_BY,
               T.LITRES AS REFUEL_LITRES
        FROM {AGENT}.DECISIONS D
        LEFT JOIN {ANALYTICS}.DIM_SITES S ON S.SITE_ID = D.SITE_ID
        LEFT JOIN {AGENT}.GENERATOR_REQUESTS R ON R.DECISION_ID = D.DECISION_ID
        LEFT JOIN {AGENT}.REFUEL_TASKS T ON T.DECISION_ID = D.DECISION_ID
        ORDER BY D.CREATED_AT DESC, D.SITE_ID
        """,
    )
    df = numbers(df, "estimated_saving_per_hour", "refuel_litres")
    df = in_nz(df, "created_at", "price_time", "reviewed_at")
    return df.assign(evidence=[json.loads(e) for e in df["evidence"]])


def pending_requests(conn) -> pd.DataFrame:
    """Requests waiting for a person, with the site's latest price in the same replay."""
    df = query(
        conn,
        f"""
        SELECT R.REQUEST_ID, R.CREATED_AT, R.ESTIMATED_SAVING_PER_HOUR, D.REASON, D.REPLAY_ID,
               D.PRICE_TIME, S.SITE_NAME, S.PRICE AS LATEST_PRICE,
               S.PRICE_TIME AS LATEST_PRICE_TIME, S.DIESEL_COST_PER_MWH,
               S.FUEL_HOURS_AVAILABLE, T.LITRES AS REFUEL_LITRES
        FROM {AGENT}.GENERATOR_REQUESTS R
        INNER JOIN {AGENT}.DECISIONS D ON D.DECISION_ID = R.DECISION_ID
        LEFT JOIN {ANALYTICS}.FCT_LIVE_SITE_STATUS S
            ON S.REPLAY_ID = D.REPLAY_ID AND S.SITE_ID = R.SITE_ID
        LEFT JOIN {AGENT}.REFUEL_TASKS T ON T.DECISION_ID = R.DECISION_ID
        WHERE R.STATUS = 'PENDING'
        ORDER BY R.CREATED_AT, R.SITE_ID
        """,
    )
    columns = ("estimated_saving_per_hour", "latest_price", "diesel_cost_per_mwh")
    df = numbers(df, *columns, "fuel_hours_available", "refuel_litres")
    return in_nz(df, "created_at", "price_time", "latest_price_time")


def review_request(conn, request_id: str, *, approve: bool, reviewer: str) -> bool:
    """Record a person's answer. Returns False if someone had already answered."""
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE {AGENT}.GENERATOR_REQUESTS "
            "SET STATUS = %s, REVIEWED_AT = SYSDATE(), REVIEWED_BY = %s "
            "WHERE REQUEST_ID = %s AND STATUS = 'PENDING'",
            ("APPROVED" if approve else "REJECTED", reviewer, request_id),
        )
        return cur.rowcount == 1


# Live prices


def latest_site_prices(conn) -> pd.DataFrame:
    """The newest checked dispatch price at each site."""
    df = query(
        conn,
        f"""
        SELECT S.SITE_ID, S.SITE_NAME, S.GRID_POINT, P.PUBLISHED_AT, P.PRICE, S.SPIKE_PRICE,
               S.DIESEL_COST_PER_MWH, S.FUEL_HOURS_AVAILABLE
        FROM {ANALYTICS}.DIM_SITES S
        INNER JOIN {ANALYTICS}.FCT_DISPATCH_PRICES P
            ON P.GRID_POINT = S.GRID_POINT AND NOT P.IS_FORECAST_PRICE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY S.SITE_ID ORDER BY P.PUBLISHED_AT DESC) = 1
        ORDER BY S.SITE_ID
        """,
    )
    columns = ("price", "spike_price", "diesel_cost_per_mwh", "fuel_hours_available")
    return in_nz(numbers(df, *columns), "published_at")


def recent_prices(conn, grid_point: str, hours: int) -> pd.DataFrame:
    """Prices in the last hours of data. Prices arrive daily, so this ends at the newest one."""
    df = query(
        conn,
        f"""
        WITH PRICES AS (
            SELECT PUBLISHED_AT, PRICE FROM {ANALYTICS}.FCT_DISPATCH_PRICES
            WHERE GRID_POINT = %s AND NOT IS_FORECAST_PRICE
        )
        SELECT PUBLISHED_AT, PRICE FROM PRICES
        WHERE PUBLISHED_AT > (SELECT DATEADD('hour', -%s, MAX(PUBLISHED_AT)) FROM PRICES)
        ORDER BY PUBLISHED_AT
        """,
        (grid_point, hours),
    )
    return in_nz(numbers(df, "price"), "published_at")


def unchecked_day(latest: pd.DataFrame, newest_loaded_day) -> bool:
    """True when a day is loaded but dbt has not checked it yet."""
    if latest.empty or pd.isna(newest_loaded_day):
        return False
    return pd.Timestamp(newest_loaded_day).date() > latest["published_at"].max().date()


# Past spikes and reports


def past_spikes(conn) -> pd.DataFrame:
    df = query(
        conn,
        f"""
        SELECT S.SITE_NAME, I.STARTED_AT, I.DURATION_MINUTES, I.PEAK_PRICE, I.AVERAGE_PRICE,
               I.IS_NATIONAL, I.NET_SAVING
        FROM {ANALYTICS}.FCT_SITE_DECISION_INPUTS I
        INNER JOIN {ANALYTICS}.DIM_SITES S ON S.SITE_ID = I.SITE_ID
        ORDER BY I.STARTED_AT DESC
        """,
    )
    df = numbers(df, "duration_minutes", "peak_price", "average_price", "net_saving")
    return in_nz(df, "started_at")


def report_facts(conn) -> pd.DataFrame:
    df = query(
        conn,
        f"""
        SELECT REPORT_WEEK, AVAILABLE_AT, HYDRO_STORAGE_PCT_OF_AVERAGE, HYDRO_STORAGE_PAGE,
               AVERAGE_PRICE, SOURCE_URL, REJECTION_REASON
        FROM {ANALYTICS}.STG_REPORT_FACTS ORDER BY AVAILABLE_AT DESC
        """,
    )
    df = numbers(df, "hydro_storage_pct_of_average", "hydro_storage_page", "average_price")
    return in_nz(df, "available_at")
