from datetime import time

from ingest import prices, replay


def row(published, grid_point="OTA2201", price="100"):
    return f"2026-07-11,38,2026-07-11T{published}.000+12:00,{grid_point},NI,N,{price}"


def content(*rows):
    return "\n".join([prices.HEADER.decode(), *rows, ""])


def test_events_are_one_publish_time_each_in_order():
    text = content(row("18:35:40"), row("18:30:40"), row("18:30:40", "BEN2201"), row("19:00:10"))
    events = replay.read_events(text, time(18, 30), time(19, 0))
    assert [[(r[2][11:19], r[3]) for r in event] for event in events] == [
        [("18:30:40", "OTA2201"), ("18:30:40", "BEN2201")],
        [("18:35:40", "OTA2201")],
    ]


def test_bad_records_have_distinct_faults():
    event = replay.read_events(content(row("18:30:40")), time(0), time.max)[0]
    repeated, missing, impossible = replay.bad_records(event)
    assert repeated == event[0]
    assert missing[6] == "" and impossible[6] == "9999999"
    assert len({r[2] for r in (repeated, missing, impossible)}) == 3
