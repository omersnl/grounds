"""The simulator's front desk inside the browser. worker.js calls these with JSON and gets JSON back."""
import gzip
import json

from grounds.agent import rules
from grounds.campus import get_campus
from grounds.scenario import Scenario
from grounds.planning import Analysis
from grounds.service import Service
from grounds.simulate import recommend, simulate
from grounds.store import MemoryStore

service = Service(MemoryStore(limit=40))


def _here(near):
    campus = get_campus()
    return campus.building.get(near or "") or campus.building["rotunda"]


def run(a):
    return service.run_dict(Scenario.model_validate(a["scenario"]))


def advice(a, progress):
    s = Scenario.model_validate(a["scenario"])
    service.check(s)
    return json.loads(gzip.decompress(
        service._once(service.key(s, "advice"), s, lambda: recommend(s, simulate(s, detail=False), progress))))


def ask(a):
    """Answer without an AI."""
    return rules.answer(a["text"], _here(a["near"]), a["minute"], a["today"], service, Scenario.model_validate(a["scenario"]), a["role"]) | {"by": "rules"}


def brief(a):
    return {"answer": rules.brief(a["result"], a["advice"]), "by": "rules"}


def handle(name, body, progress):
    a = json.loads(body)
    if name == "analysis":
        return gzip.decompress(service.analysis(Analysis.model_validate(a), progress)).decode()
    out = advice(a, progress) if name == "advice" else {"run": run, "ask": ask, "brief": brief}[name](a)
    return json.dumps(out, separators=(",", ":"))
