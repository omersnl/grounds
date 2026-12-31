"""HTTP API. Run with: uvicorn grounds.api:app"""
from __future__ import annotations

import gzip
import json
import logging
import os
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock, Thread

import anthropic
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from .agent import claude, rules
from .agent.prompt import brief_text
from .campus import get_campus
from .live import LiveBuses, Offline
from .places import neighbourhood
from .planning import Analysis
from .scenario import MEASURES, DayType, Role, Scenario, Strict
from .service import Busy, Service, UnknownPlace

log = logging.getLogger("grounds")
WEB = Path(os.environ.get("GROUNDS_WEB", Path(__file__).resolve().parents[2] / "web/dist"))


class Limiter:
    """Token bucket per visitor. In memory, so each server counts separately; see Scaling in the README."""

    def __init__(self, per_minute: int, burst: int):
        self.rate, self.burst = per_minute / 60, burst
        self.seen: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self.lock = Lock()

    def take(self, who: str) -> None:
        now = time.monotonic()
        with self.lock:
            tokens, last = self.seen.pop(who, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            self.seen[who] = (tokens - 1 if tokens >= 1 else tokens, now)
            while len(self.seen) > 10_000:
                self.seen.popitem(last=False)
        if tokens < 1:
            raise HTTPException(429, "That's a lot of requests. Give it a minute.", headers={"Retry-After": "30"})


def visitor(request: Request) -> str:
    # Only believe the forwarded address when a proxy we run sets it.
    if os.environ.get("TRUST_PROXY") == "1" and (chain := request.headers.get("x-forwarded-for")):
        return chain.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


ask_limit, run_limit = Limiter(8, 6), Limiter(30, 20)
service: Service
live = LiveBuses()


def warm() -> None:
    """Compute the ordinary days up front so the first visitor doesn't wait."""
    for day in ("academic", "exam", "recess"):
        for weekend in (False, True):
            try:
                service.run(Scenario(day_type=day, weekend=weekend))
            except Exception:
                log.exception("warm-up failed for %s", day)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global service
    service = Service()
    if os.environ.get("WARM", "1") == "1":
        Thread(target=warm, daemon=True).start()
    yield


app = FastAPI(title="Grounds", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2000)


@app.exception_handler(Busy)
async def busy(_, __):
    return JSONResponse({"detail": "The simulator is busy. Try again in a few seconds."}, 503, headers={"Retry-After": "5"})


@app.exception_handler(Offline)
async def offline(_, __):
    return JSONResponse({"detail": "UVA's bus tracker isn't answering right now."}, 503, headers={"Retry-After": "15"})


@app.exception_handler(UnknownPlace)
async def unknown(_, err):
    return JSONResponse({"detail": str(err)}, 422)


def zipped(body: bytes, request: Request, cache: str) -> Response:
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(body, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": cache, "Vary": "Accept-Encoding"})
    return Response(gzip.decompress(body), media_type="application/json", headers={"Cache-Control": cache, "Vary": "Accept-Encoding"})


@app.get("/api/health")
def health():
    return {"ok": service.store.ping(), "ai": bool(ai_ready()), "prepared_games": sum(k.endswith("-advice") for k in service.baked)}


@app.get("/api/campus")
def campus():
    c = get_campus()
    routes = [{"id": r["id"], "name": r["name"], "color": r["color"], "stops": r["stops"], "path": r["path"], "service": r["service"]} for r in c.routes]
    keep = ("id", "name", "kind", "lon", "lat", "capacity", "capacity_basis", "capacity_source", "aliases", "floors")
    return {"source": c.source, "buildings": [{k: b[k] for k in keep} | {"bookable": bool(b["bookable"])} for b in c.buildings],
            "stops": c.stops, "routes": routes, "parking": c.parking, "measures": MEASURES, "games": c.jpj["games"],
            "widths": [round(float(w), 1) for w in c.width]}


@app.post("/api/scenarios")
def run(s: Scenario, request: Request):
    run_limit.take(visitor(request))
    return zipped(service.run(s), request, "no-store")


@app.get("/api/scenarios/{key}")
def saved(key: str, request: Request):
    body = service.saved(key) if len(key) < 60 else None
    if not body:
        raise HTTPException(404, "That scenario has expired. Run it again.")
    return zipped(body, request, "public, max-age=86400")


@app.get("/api/buses")
def buses(response: Response):
    response.headers["Cache-Control"] = "public, max-age=5"
    return {"basis": "observed", "buses": live.get()}


@app.post("/api/analysis")
def analysis(query: Analysis, request: Request):
    run_limit.take(visitor(request))
    return zipped(service.analysis(query), request, "no-store")


@app.post("/api/advice/stream")
def stream_advice(s: Scenario, request: Request):
    run_limit.take(visitor(request))
    service.check(s)

    def events():
        # Each iteration runs at most one trial in Starlette's worker pool.
        # Disconnecting between events stops the remaining search.
        yield ": starting\n\n"
        try:
            for update in service.advice_updates(s):
                yield f"data: {json.dumps(update)}\n\n"
        except Busy:
            yield 'data: {"error":"The simulator is busy. Retry to resume the comparison."}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


@app.post("/api/advice")
def advice(s: Scenario, request: Request):
    run_limit.take(visitor(request))
    return zipped(service.advice(s), request, "no-store")


@app.get("/api/graph/{node:path}")
def graph(node: str):
    found = neighbourhood(node)
    if not found:
        raise HTTPException(404, "Nothing by that name")
    return found


class Question(Strict):
    text: str = Field(min_length=2, max_length=500)
    minute: int = Field(ge=0, le=1560)
    day_type: DayType = "academic"
    weekend: bool = False
    near: str | None = Field(None, max_length=80)
    role: Role = "fan"                       # the same question gets different advice
    scenario: Scenario | None = None         # what's on screen, so "the game" means something


def ai_ready() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


@app.post("/api/ask")
def ask(q: Question, request: Request):
    ask_limit.take(visitor(request))
    started = time.monotonic()
    here = get_campus().building.get(q.near or "") or get_campus().building["rotunda"]
    today = {"day_type": q.day_type, "weekend": q.weekend}
    by = "rules"
    if ai_ready():
        try:
            out, by = claude.answer(q.text, here, q.minute, today, service, now=q.scenario, role=q.role), "claude"
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as err:
            log.warning("Claude unavailable, using rules: %s", type(err).__name__)
            out = rules.answer(q.text, here, q.minute, today, service, q.scenario, q.role)
    else:
        out = rules.answer(q.text, here, q.minute, today, service, q.scenario, q.role)
    service.store.log_question(q.text, by, out["tools"], int((time.monotonic() - started) * 1000))
    return out | {"by": by}


@app.post("/api/brief")
def brief(s: Scenario, request: Request):
    """Explain the plan. Numbers come from the simulation; Claude only puts them into words."""
    ask_limit.take(visitor(request))
    result, plan = service.run_dict(s), json.loads(gzip.decompress(service.advice(s)))
    if not plan["options"]:
        raise HTTPException(422, "Briefings are for events of 2,500 or more people.")
    if ai_ready():
        try:
            if (out := claude.brief(brief_text(result, plan)))["answer"]:
                return out | {"by": "claude"}
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as err:
            log.warning("Claude unavailable, using rules: %s", type(err).__name__)
    return {"answer": rules.brief(result, plan), "by": "rules"}


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
