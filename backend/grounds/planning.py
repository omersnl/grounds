"""On-demand staff analysis. All prices and staffing levels are illustrative."""
from itertools import combinations

from pydantic import Field, model_validator

from .scenario import BIG, Scenario, Strict
from .simulate import FLEET, at_jpj, measures_for, simulate


class Limits(Strict):
    budget: int = Field(ge=0, le=1_000_000)
    staff: int = Field(ge=0, le=1000)
    buses: int = Field(ge=0, le=1000)


class Analysis(Strict):
    scenario: Scenario
    limits: Limits | None = None

    @model_validator(mode="after")
    def check_event(self):
        if not self.scenario.event or self.scenario.event.attendees < BIG:
            raise ValueError("Choose an event with at least 2,500 attendees.")
        if self.limits and self.scenario.measures:
            raise ValueError("Compare plans from the original event.")
        return self

    def tag(self):
        p = self.limits
        return f"plan-{p.budget}-{p.staff}-{p.buses}" if p else "sensitivity"


def costs(s):
    park = FLEET["The Park shuttle"]
    buses = park if at_jpj(s) else sum(FLEET.values()) - park
    return {
        "stagger_exit": (3000, 6, 0),
        "open_lots": (1200, 4, 0),
        "early_doors": (800, 3, 0),
        "open_streets": (1800, 8, 0),
        "copeley_one_way": (1500, 5, 0),
        "extra_shuttles": (500 * buses, buses, buses),
    }


def analyze(req: Analysis, progress=lambda done, note: None, *, trial=None):
    trial = trial or simulate
    s, limits = req.scenario, req.limits
    if limits is None:
        # The full range is a sensitivity check, with the current plan held fixed.
        n = s.event.attendees
        high = min(70_000, round(n * 1.1))
        if at_jpj(s) and n <= 14_623:
            high = min(high, 14_623)
        counts = sorted({max(BIG, min(high, round(n * i / 100))) for i in (90, 95, 100, 105, 110)})
        rows = []
        for count in counts:
            progress(len(rows) + 1, "Testing attendance")
            event = s.event.model_copy(update={"attendees": count})
            m = trial(s.model_copy(update={"event": event}), detail=False)["metrics"]
            rows.append({"attendance": count, "delay": m["lost"], "clear": m["clear_minutes"]})
        return {"samples": rows}

    rates = costs(s)
    available = sorted(measures_for(s))
    best, runs = None, 0
    for size in range(4):
        for subset in combinations(available, size):
            dollars, staff, buses = (sum(rates[m][i] for m in subset) for i in range(3))
            if dollars > limits.budget or staff > limits.staff or buses > limits.buses:
                continue
            runs += 1
            progress(runs, "Comparing feasible plans")
            delay = trial(s.model_copy(update={"measures": list(subset)}), detail=False)["metrics"]["lost"]
            if not subset:
                baseline = delay
            candidate = (delay, dollars, staff, buses, subset)
            if best is None or candidate < best:
                best = candidate
    delay, dollars, staff, buses, measures = best
    return {"before": baseline, "after": delay, "measures": measures, "runs": runs,
            "cost": dollars, "staff": staff, "buses": buses,
            "rates": {m: rates[m] for m in available}}
