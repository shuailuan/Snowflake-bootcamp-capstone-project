from datetime import date

import pytest

from ingest import prices

DAY = date(2026, 7, 1)
NEXT_DAY = date(2026, 7, 2)


def csv_file(day, *values):
    rows = [f"{day},1,{day}T00:0{n}:00.000+12:00,OTA2201,NI,N,{v}" for n, v in enumerate(values)]
    return "\n".join([prices.HEADER.decode(), *rows, ""]).encode()


class FakeSource:
    """Stands in for the Authority's website."""

    def __init__(self):
        self.files = {}
        self.requested = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def get(self, url, headers, timeout):
        name = url.rsplit("/", 1)[1]
        self.requested.append(name)
        response = prices.requests.Response()
        content = self.files.get(name)
        etag = str(hash(content))
        if content is None:
            response.status_code = 404
        elif headers.get("If-None-Match") == etag:
            response.status_code = 304
        else:
            response.status_code = 200
            response._content = content
            response.headers["ETag"] = etag
        return response


@pytest.fixture
def source(monkeypatch):
    fake = FakeSource()
    monkeypatch.setattr(prices, "http_session", lambda: fake)
    return fake


def loaded_prices(conn):
    return [
        row[0]
        for row in conn.query(
            f"SELECT DOLLARS_PER_MEGAWATT_HOUR FROM {prices.SCHEMA}.DISPATCH_PRICES "
            "ORDER BY SOURCE_FILE, SOURCE_ROW_NUMBER"
        )
    ]


def test_second_run_loads_nothing_again(conn, source):
    source.files[prices.file_name(DAY)] = csv_file(DAY, 10, 20)
    source.files[prices.file_name(NEXT_DAY)] = csv_file(NEXT_DAY, 30)
    first = prices.load_range(conn, DAY, NEXT_DAY)
    source.requested.clear()
    second = prices.load_range(conn, DAY, NEXT_DAY)

    assert first == {"loaded": 2, "rows": 3, "missing": 0, "unchanged": 0}
    assert second == {"loaded": 0, "rows": 0, "missing": 0, "unchanged": 2}
    assert source.requested == []
    assert loaded_prices(conn) == ["10", "20", "30"]


def test_recheck_replaces_only_a_revised_file(conn, source):
    source.files[prices.file_name(DAY)] = csv_file(DAY, 10, 20)
    source.files[prices.file_name(NEXT_DAY)] = csv_file(NEXT_DAY, 30)
    prices.load_range(conn, DAY, NEXT_DAY)
    source.files[prices.file_name(DAY)] = csv_file(DAY, 11)
    result = prices.load_range(conn, DAY, NEXT_DAY, recheck=True)

    assert result == {"loaded": 1, "rows": 1, "missing": 0, "unchanged": 1}
    assert loaded_prices(conn) == ["11", "30"]


def test_missing_file_is_logged_then_loaded_when_it_appears(conn, source):
    assert prices.load_range(conn, DAY, DAY)["missing"] == 1
    status = f"SELECT STATUS FROM {prices.SCHEMA}.PRICE_FILE_LOADS"
    assert conn.query(status) == [("MISSING",)]

    source.files[prices.file_name(DAY)] = csv_file(DAY, 10)
    prices.load_range(conn, DAY, DAY)
    assert conn.query(status) == [("LOADED",)]
    assert loaded_prices(conn) == ["10"]


def test_loaded_rows_survive_if_the_source_drops_the_file(conn, source):
    source.files[prices.file_name(DAY)] = csv_file(DAY, 10)
    prices.load_range(conn, DAY, DAY)
    source.files.clear()
    prices.load_range(conn, DAY, DAY, recheck=True)
    assert loaded_prices(conn) == ["10"]


def test_incomplete_copy_is_rolled_back_and_can_be_repeated(conn, source):
    source.files[prices.file_name(DAY)] = csv_file(DAY, 10, 20)
    conn.drop_last_row = True
    with pytest.raises(RuntimeError, match="Row counts differ"):
        prices.load_range(conn, DAY, DAY)
    assert loaded_prices(conn) == []

    conn.drop_last_row = False
    prices.load_range(conn, DAY, DAY)
    assert loaded_prices(conn) == ["10", "20"]


@pytest.mark.parametrize(
    "content",
    [
        b"<!DOCTYPE html>\n<html></html>\n",
        prices.HEADER + b"\n",
        prices.HEADER + b"\n2026-07-01,1,OTA2201\n",
    ],
    ids=["web page", "no rows", "missing columns"],
)
def test_unexpected_file_stops_the_load(conn, source, content):
    source.files[prices.file_name(DAY)] = content
    with pytest.raises(ValueError, match="20260701"):
        prices.load_range(conn, DAY, DAY)
    assert loaded_prices(conn) == []


def test_replay_days_are_never_loaded(conn, source):
    prices.load_range(conn, date(2026, 7, 10), date(2026, 7, 12))
    assert sorted(source.requested) == [
        "20260710_DispatchEnergyPrices.csv",
        "20260712_DispatchEnergyPrices.csv",
    ]


def test_month_ranges_cover_every_day_once():
    assert prices.month_ranges(date(2025, 12, 30), date(2026, 2, 1)) == [
        (date(2025, 12, 30), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 1)),
    ]


def test_history_start_is_three_years():
    assert prices.history_start(date(2026, 12, 21)) == date(2023, 12, 22)
    assert prices.history_start(date(2028, 2, 29)) == date(2025, 3, 1)
