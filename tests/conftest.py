"""A local stand-in for Snowflake, so the tests need no account and no network.

fakesnow runs the SQL. It cannot run the loaders' PUT, COPY and REMOVE commands, so
FakeCursor stands in for those three. Everything else is the loaders' own SQL.
"""

import gzip
import re
from pathlib import Path

import fakesnow
import pytest
import snowflake.connector

from ingest import prices

SETUP = Path(__file__).parents[1] / "sql" / "setup.sql"


class FakeCursor:
    def __init__(self, cur, drop_last_row):
        self.cur = cur
        self.drop_last_row = drop_last_row

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def __getattr__(self, name):
        return getattr(self.cur, name)

    def execute(self, sql, params=None):
        command = sql.split()[0]
        if command == "PUT":
            path = Path(re.search(r"'file://(.+?)'", sql).group(1))
            self.staged = sorted(path.parent.glob(path.name))
            assert self.staged
        elif command == "COPY":
            rows = []
            for path in self.staged:
                lines = gzip.decompress(path.read_bytes()).decode().splitlines()[1:]
                rows += [(*x.split(","), path.stem, n) for n, x in enumerate(lines, start=2)]
            rows = rows[:-1] if self.drop_last_row else rows
            self.cur.executemany(
                f"INSERT INTO {prices.SCHEMA}.DISPATCH_PRICES "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP())",
                rows,
            )
        elif command != "REMOVE":
            self.cur.execute(sql, params)
        return self


class FakeConnection:
    drop_last_row = False

    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
        return FakeCursor(self.conn.cursor(), self.drop_last_row)

    def query(self, sql):
        return self.conn.cursor().execute(sql).fetchall()


@pytest.fixture
def conn():
    with fakesnow.patch():
        real = snowflake.connector.connect(database="BOOTCAMP", schema="STUDENT_YIMU_CAPSTONE")
        for sql in re.sub(r"--.*", "", SETUP.read_text()).split(";"):
            if sql.strip() and "WAREHOUSE" not in sql:
                real.cursor().execute(sql)
        yield FakeConnection(real)
