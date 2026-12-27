import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from agent import decide

START = datetime(2024, 8, 13, 17, 0)
SITE = decide.Site(
    replay_id="r1",
    site_id="S01",
    site_name="Test site",
    price_time=START + timedelta(minutes=15),
    price=750.0,
    peak_price=800.0,
    spike_started_at=START,
    spike_minutes=15.0,
    is_national=True,
    diesel_cost_per_mwh=540.0,
    fuel_hours_available=24.0,
    generator_mw=2.0,
    tank_litres=10000.0,
    fuel_litres=8000.0,
)
PASSAGES = [
    {"passage_id": "a.pdf#2", "source_url": "u", "page": 2, "available_at": "t", "text": "x"}
]


def answer(action, cited=("a.pdf#2",)):
    return json.dumps({"action": action, "reason": "Storage is low.", "cited": list(cited)})


@pytest.mark.parametrize(
    ("change", "allowed"),
    [
        ({}, decide.REQUEST),
        ({"fuel_hours_available": 2.0}, decide.REQUEST_AND_REFUEL),
        ({"price": 540.0}, None),
        ({"spike_minutes": 9.9}, None),
        ({"fuel_hours_available": 0.4}, None),
    ],
    ids=["enough fuel", "low fuel", "not worth it", "too short", "almost empty"],
)
def test_rules_limit_what_the_model_may_choose(change, allowed):
    assert decide.rule_check(replace(SITE, **change))[0] == allowed


@pytest.mark.parametrize(
    "text",
    [
        "I would start the generator.",
        "{not json}",
        '{"action": "request_generator"}',
        answer("start_generator_now"),
        answer(decide.REQUEST_AND_REFUEL),
    ],
    ids=["prose", "broken", "no reason", "unknown action", "action not allowed"],
)
def test_an_unusable_answer_becomes_a_hold(text):
    decision = decide.read_answer(text, decide.REQUEST, PASSAGES)
    assert (decision.action, decision.decided_by) == (decide.HOLD, "rules")


def test_invented_citations_are_dropped():
    text = f"```json\n{answer(decide.REQUEST, ['a.pdf#2', 'invented#9'])}\n```"
    decision = decide.read_answer(text, decide.REQUEST, PASSAGES)
    assert decision.action == decide.REQUEST
    assert decision.cited == ("a.pdf#2",)


@pytest.fixture
def model(monkeypatch):
    calls = []
    reply = {"text": answer(decide.REQUEST)}
    monkeypatch.setattr(decide, "find_passages", lambda cur, before: PASSAGES)
    monkeypatch.setattr(
        decide, "ask_model", lambda cur, prompt: calls.append(prompt) or reply["text"]
    )
    return calls, reply


def rows(conn, table, columns="*"):
    return conn.query(f"SELECT {columns} FROM {decide.AGENT}.{table}")


def test_a_spike_gets_only_one_generator_request(conn, model):
    calls, _ = model
    with conn.cursor() as cur:
        decide.review(cur, SITE)
        decide.review(cur, replace(SITE, price_time=START + timedelta(hours=1)))
    assert len(calls) == 1
    assert [float(r[0]) for r in rows(conn, "GENERATOR_REQUESTS", "ESTIMATED_SAVING_PER_HOUR")] == [
        420.0
    ]
    assert rows(conn, "GENERATOR_REQUESTS", "STATUS") == [("PENDING",)]
    assert rows(conn, "REFUEL_TASKS") == []


def test_low_fuel_also_creates_a_refuel_task(conn, model):
    model[1]["text"] = answer(decide.REQUEST_AND_REFUEL)
    with conn.cursor() as cur:
        decide.review(cur, replace(SITE, fuel_hours_available=2.0, fuel_litres=2500.0))
    assert rows(conn, "REFUEL_TASKS", "LITRES, STATUS") == [(7500, "OPEN")]


def test_a_held_spike_is_reviewed_again_after_a_wait(conn, model):
    calls, reply = model
    reply["text"] = answer(decide.HOLD)
    with conn.cursor() as cur:
        for minutes in (15, 20, 31):
            decide.review(cur, replace(SITE, price_time=START + timedelta(minutes=minutes)))
    assert len(calls) == 2
    assert rows(conn, "GENERATOR_REQUESTS") == []


def test_a_failed_model_call_becomes_one_logged_hold(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(decide, "find_passages", lambda cur, before: PASSAGES)
    monkeypatch.setattr(decide, "ask_model", lambda cur, prompt: calls.append(prompt))
    with conn.cursor() as cur:
        for minutes in (15, 16):
            decide.review(cur, replace(SITE, price_time=START + timedelta(minutes=minutes)))
    assert len(calls) == 2
    assert rows(conn, "DECISIONS", "DECISION, REASON") == [("hold", decide.NO_MODEL)]
    assert rows(conn, "GENERATOR_REQUESTS") == []


def test_a_blocked_spike_is_logged_once_without_asking_the_model(conn, model):
    short = replace(SITE, spike_minutes=5.0)
    with conn.cursor() as cur:
        decide.review(cur, short)
        decide.review(cur, short)
    assert model[0] == []
    assert rows(conn, "DECISIONS", "DECISION, DECIDED_BY") == [("hold", "rules")]
