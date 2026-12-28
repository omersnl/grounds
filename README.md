# Grounds

A 3D simulation of the University of Virginia. Move through the day to see how full buildings get and where people walk, then change something: a football game in the rain, a closed library, a suspended bus line. The model works out what happens and which fixes would help. You can also just ask in plain English.

**Everything about crowds is a model estimate, not a live count.** UVA does not publish occupancy. The map, bus stops and paths are real; [what's real and what's estimated](#whats-real-and-whats-estimated) lists the rest. This is an independent student project, not affiliated with UVA.

## Run it

```bash
docker compose up --build        # then open http://localhost:8000
```

Without Docker:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e "./backend[dev]"
(cd web && npm ci && npm run build)
uvicorn grounds.api:app --app-dir backend
```

For live reload, run `npm run dev` in `web/` alongside the API.

Questions work out of the box with a small rule parser. To let Claude answer them, set `ANTHROPIC_API_KEY` before starting. It uses `claude-opus-5-6`, which needs 30-day data retention; set `GROUNDS_MODEL` to change it.

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Postgres for saved scenarios and questions. Without it they live in memory. |
| `ANTHROPIC_API_KEY` | Turns on Claude for questions. |
| `SIM_SLOTS` | Simulations allowed at once per process (default 2). |
| `TRUST_PROXY=1` | Read visitor addresses from `X-Forwarded-For`. Set only behind your own proxy. |

## How it fits together

```
Overture Maps ─► pipeline/ ─► campus.json ─► backend/ (FastAPI) ─► web/ (React + deck.gl)
                 + curated facts               │      │
                                               │      └─ agent/   question ─► tool call ─► answer
                                               └─ simulate.py    scenario ─► forecast
                                                  saved in Postgres by a hash of its inputs
```

| Path | Contents |
|---|---|
| `pipeline/` | Downloads map data and builds the campus network |
| `data/curated/campus.yaml` | Facts and judgements added by hand, with sources |
| `backend/grounds/campus.py` | Path and road networks, shortest paths |
| `backend/grounds/baseline.py` | An ordinary day: occupancy, trips, buses |
| `backend/grounds/simulate.py` | Events: parking, walking, shuttles, traffic, fixes |
| `backend/grounds/places.py` | Study spots, venue ranking, knowledge graph |
| `backend/grounds/agent/` | Claude tool loop and the rule-based fallback |
| `backend/tests/` | Model sanity checks, API tests, question evaluation set |

## What's real and what's estimated

| Real | Estimated |
|---|---|
| Buildings, paths, roads, stops, lots ([Overture Maps](https://overturemaps.org), includes OpenStreetMap) | How full buildings are |
| Bus frequency ([UVA Transit](https://parking.virginia.edu/transitroutes)), except the Purple Line | Exact bus paths and stop order |
| Scott Stadium, Shannon Library and Emmet/Ivy Garage capacity | Every other capacity, from mapped area |
| Game-day lots and shuttle routes ([Virginia Athletics](https://virginiasports.com/football-gameday-parking)) | Shuttle fleet size, how people travel, where cars come from |

One outside check so far: the model puts about 37,000 people on Grounds on a weekday morning, and [UVA's 2019 transport plan](https://officearchitect.virginia.edu/sites/officearchitect/files/2021-01/UVATPPlan2019.pdf) counts about 38,300. Crowd and traffic forecasts have not been compared with a real game.

## Tests

```bash
cd backend && pytest                       # add TEST_DATABASE_URL to cover Postgres
RUN_AI_EVALS=1 pytest -k claude_evals      # same questions through Claude; costs money
```

## Scaling

Measured on a 4-core machine with one API process: a new event scenario takes about 2 seconds, and saved ones serve at about 450 requests a second.

1. **Now.** One server and one Postgres. Identical scenarios run once and are saved, so popular ones are cheap.
2. **More visitors.** Put a CDN in front: `/api/scenarios/{id}` never changes, so it can cache them. Add API servers; Postgres already shares results between them. Move the rate limiter to Redis, since it counts per server today.
3. **More simulation.** Move `simulate()` behind a queue with its own workers, so a rush of new scenarios can't slow page loads.
4. **More campuses.** Everything UVA-specific is in `data/`. Load one campus file per school.

## Refreshing the map

```bash
pip install -e "./backend[pipeline]"
python pipeline/fetch_overture.py && python pipeline/build_campus.py
```

Map data © Overture Maps Foundation and OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
