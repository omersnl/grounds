"""Evaluation set: a question should become the right tool call.

The rule parser runs on every commit. Set ANTHROPIC_API_KEY and RUN_AI_EVALS=1 to put
Claude through the same cases (this costs money).
"""
import os
import sys
from datetime import datetime

import pytest
from pydantic import ValidationError

from grounds.agent import claude, rules
from grounds.agent.prompt import question_text, tool_list
from grounds.agent.tools import TOOLS
from grounds.campus import get_campus

WEEKDAY = {"day_type": "academic", "weekend": False}
CASES = [
    ("UVA is playing Virginia Tech at Scott Stadium this Saturday at 7 PM. Assume 55,000 attendees and heavy rain starting at 5 PM. Simulate the impact on campus transportation, parking, and pedestrian congestion.",
     "run_scenario", {"weekend": True, "event.venue_id": "scott-stadium", "event.attendees": 55_000, "event.start": 1140, "weather.kind": "rain", "weather.start": 1020}),
    ("If 45,000 people attend Saturday's football game, which transportation routes will experience the most congestion?",
     "run_scenario", {"weekend": True, "event.venue_id": "scott-stadium", "event.attendees": 45_000}),
    ("What would happen if Alderman Library closed during finals week?", "run_scenario", {"day_type": "exam", "closed_buildings": ["shannon-library"]}),
    ("What if there was a major snowstorm?", "run_scenario", {"weather.kind": "snow"}),
    ("A sold-out basketball game at JPJ at 7pm", "run_scenario", {"event.venue_id": "john-paul-jones-arena", "event.attendees": 14_623, "event.start": 1140}),
    ("What happens if the Gold Line is suspended?", "run_scenario", {"suspended_routes": ["gold"]}),
    ("Where should I study right now if I want somewhere quiet, within a 10-minute walk, with food nearby?", "study_spots", {"quiet": True, "max_walk_minutes": 10}),
    ("Find the optimal location for a Turkish Student Association event expecting 150 attendees, considering transportation, competing events, and available venues.", "rank_venues", {"attendees": 150}),
    ("How busy is Clemons at 9pm?", "how_busy", {"building_id": "clemons-library", "minute": 1260}),
    ("How long is the walk from the Rotunda to O-Hill?", "walk_time", {"from_building_id": "rotunda", "to_building_id": "observatory-hill-dining"}),
]


FOLLOW_UPS = [     # asked with the Louisville game on screen
    ("Where should I park without a pass?", "where_to_park", {"event.attendees": 13_000, "event.start": 1140}),
    ("Which lot should I use for the Duke game?", "where_to_park", {"event.attendees": 14_623, "event.start": 1080, "weekend": True}),
    ("What would help the most?", "recommend_plan", {"event.attendees": 13_000}),
    ("What if it rains starting at 5 PM?", "run_scenario", {"event.start": 1140, "weather.kind": "rain", "weather.start": 1020}),
    ("What if Copeley Road is closed?", "run_scenario", {"copeley": "closed"}),
    ("What if 9,000 people come?", "run_scenario", {"event.attendees": 9_000}),
    ("How busy is Clemons at 9pm?", "how_busy", {"building_id": "clemons-library"}),
]


def dig(d, path):
    for k in path.split("."):
        d = d[k] if d else None
    return d


@pytest.mark.parametrize("question,tool,expected", CASES)
def test_rules(question, tool, expected):
    name, args = rules.parse(question, 840, WEEKDAY)
    assert name == tool
    assert {k: dig(args, k) for k in expected} == expected


@pytest.mark.parametrize("question,tool,expected", FOLLOW_UPS)
def test_follow_ups_change_the_game_on_screen(question, tool, expected, jpj):
    name, args = rules.parse(question, 840, WEEKDAY, jpj)
    assert name == tool
    assert {k: dig(args, k) for k in expected} == expected


def test_a_question_about_the_game_on_screen_never_becomes_football(jpj):
    _, args = rules.parse("How do I get home from the game?", 840, WEEKDAY, jpj)
    assert args["event"]["venue_id"] == "john-paul-jones-arena"
    assert rules.parse("Is the game any good?", 840, WEEKDAY, jpj) is None
    _, args = rules.parse("What if the Gold Line is suspended during the game?", 840, WEEKDAY, jpj)
    assert args["event"]["attendees"] == 13_000 and args["suspended_routes"] == ["gold"]


def test_parking_answer_names_a_lot_the_reader_can_use(service, jpj):
    text = rules.answer("Where should I park?", get_campus().building["rotunda"], 840, WEEKDAY, service, jpj)["answer"]
    assert "Garage" in text and "forecast" in text


def test_fans_and_staff_get_different_advice(service, jpj):
    ask = lambda role: rules.answer("What would help the most?", get_campus().building["rotunda"], 840, WEEKDAY, service, jpj, role)["answer"]
    fan, staff = ask("fan"), ask("staff")
    assert "Park:" in fan and "Leave:" in fan and "best single step" not in fan
    assert "best single step" in staff


def test_tool_schemas_stand_alone():
    assert "$ref" not in str(tool_list())


def test_rules_admit_defeat(service):
    assert "didn't catch" in rules.answer("Who won the 1995 Orange Bowl?", {}, 840, WEEKDAY, service)["answer"]


def test_answers_are_marked_as_estimates(service):
    here = get_campus().building["rotunda"]
    assert "estimated" in rules.answer(CASES[6][0], here, 840, WEEKDAY, service)["answer"]
    closed = rules.answer(CASES[2][0], here, 840, WEEKDAY, service)
    assert "forecast" in closed["answer"] and closed["actions"][0]["type"] == "scenario"


class Block:
    def __init__(self, **k):
        self.__dict__.update(k)


class FakeClaude:
    """Plays back scripted replies so the tool loop can be tested without a network."""
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.beta = self.messages = self

    def create(self, **k):
        self.sent.append([*k["messages"]])
        return self.replies.pop(0)


def test_claude_loop_runs_tools_and_reports_bad_input():
    here = get_campus().building["rotunda"]
    use = lambda i, name, args: Block(type="tool_use", id=i, name=name, input=args)
    fake = FakeClaude(
        Block(stop_reason="tool_use", content=[use("a", "find_place", {"query": "jpj"}), use("b", "how_busy", {"building_id": "x", "minute": 99999})]),
        Block(stop_reason="end_turn", model="claude-haiku-5-5", content=[Block(type="text", text="JPJ is on Massie Road.")]))
    out = claude.answer("Where is JPJ?", here, 840, WEEKDAY, None, client=fake)
    results = fake.sent[1][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"] and results[1]["is_error"]
    assert out["model"] == "claude-haiku-5-5"
    assert out["answer"].startswith("JPJ") and out["actions"][0]["id"] == "john-paul-jones-arena"


def test_claude_is_told_the_real_date_and_the_date_of_the_game(jpj):
    game = get_campus().jpj["games"][0]
    now = jpj.model_copy(update={"title": f"{game['opponent']} at JPJ"})
    text = question_text("What should we do?", {}, 1032, WEEKDAY, now, real=datetime(2026, 12, 29, 16, 53))
    assert "real date and time is Tuesday, December 29, 2026, 4:53 PM" in text and "map is set to 5:12 PM" in text
    assert f"That game is on {datetime.fromisoformat(game['date']):%A, %B %-d, %Y}." in text
    assert "That game is on" not in question_text("Where can I study?", {}, 1032, WEEKDAY, None)


def test_claude_refusal_runs_nothing():
    fake = FakeClaude(Block(stop_reason="refusal", content=[]))
    assert claude.answer("x", {}, 840, WEEKDAY, None, client=fake)["actions"] == []


@pytest.mark.parametrize("model,has_fallback", [("claude-haiku-5-5", False), ("claude-opus-5-6", True)])
def test_each_model_gets_only_settings_it_accepts(model, has_fallback, monkeypatch):
    sent = {}
    client = Block(messages=Block(create=lambda **k: sent.update(k)), beta=Block(messages=Block(create=lambda **k: sent.update(k))))
    monkeypatch.setattr(claude, "MODEL", model)
    claude.send(client, max_tokens=10, messages=[])
    assert sent["model"] == model and ("fallbacks" in sent) == ("betas" in sent) == has_fallback


@pytest.fixture(scope="module")
def tokens():
    """Adds up what the AI questions used and prints it at the end."""
    used = {"read": 0, "written": 0, "calls": 0}
    yield used
    if used["calls"]:
        print(f"\n{claude.MODEL}: {used['calls']} calls, {used['read']:,} tokens read, {used['written']:,} written", file=sys.__stderr__)


@pytest.mark.skipif(os.environ.get("RUN_AI_EVALS") != "1", reason="costs money; set RUN_AI_EVALS=1")
@pytest.mark.parametrize("question,tool,expected,follow_up", [(*c, False) for c in CASES] + [(*c, True) for c in FOLLOW_UPS])
def test_claude_evals(question, tool, expected, follow_up, service, jpj, tokens, monkeypatch):
    calls, real, send = [], claude.call, claude.send

    def counted(*a, **k):
        reply = send(*a, **k)
        u = reply.usage
        tokens["calls"] += 1
        tokens["read"] += u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
        tokens["written"] += u.output_tokens
        return reply

    def fits(name, args):
        try:
            args = TOOLS[name].model_validate(args).model_dump()         # fills in defaults the model left out
        except ValidationError:
            return False
        return name == tool and all(dig(args, k) == v for k, v in expected.items())

    monkeypatch.setattr(claude, "send", counted)
    monkeypatch.setattr(claude, "call", lambda n, a, s, h: (calls.append((n, a)), real(n, a, s, h))[1])
    claude.answer(question, get_campus().building["rotunda"], 840, WEEKDAY, service, now=jpj if follow_up else None, role="staff")
    assert any(fits(n, a) for n, a in calls), calls
