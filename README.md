# Grounds

An interactive campus digital twin for simulating and optimizing game-day operations at the University of Virginia.

[Open the browser demo](https://omersnl.github.io/grounds/)

For the 14,000-person SMU scenario at JPJ, the Python model estimates **30.2 minutes of delay per fan**. Adding a postgame program, opening overflow lots and opening doors earlier brings the estimate to **13.5 minutes**. Voluntary extra time spent at the venue is excluded. These numbers describe a simulation. Field validation is pending.

Before changes:

<img width="1091" height="880" alt="Screenshot 2026-12-31 at 1 17 40 PM" src="https://github.com/user-attachments/assets/b10d3ae3-e71f-4ead-9054-085e5411e9de" />

After changes:

<img width="1078" height="885" alt="Screenshot 2026-12-31 at 1 17 58 PM" src="https://github.com/user-attachments/assets/512f8002-23bb-435e-bae9-12137a5c28f2" />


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

To build the version that needs no server, see the top of `pipeline/record_demo.py`. The `demo` workflow builds it and puts it on GitHub Pages.

### Let Claude answer questions

Questions work out of the box with a small rule parser. To let Claude answer them instead, put an [API key](https://platform.claude.com/settings/keys) in a file called `.env` next to `docker-compose.yml`. Git ignores that file. Never commit the key or paste it anywhere else.

```
ANTHROPIC_API_KEY=your key
```

Then run `docker compose up --build` and ask something. The note under the answer names the model, such as "Answered by Claude Haiku 5.5", when Claude wrote it. If it says "built-in rules", `docker compose logs app` shows why, for example `AuthenticationError` for a mistyped key.

It uses `claude-haiku-5-5`, the cheapest current model. A question makes two or three calls and should cost well under a cent. To use another model, add a line such as `GROUNDS_MODEL=claude-opus-5-6`, which costs about 40 times as much per token.

To check that Claude turns questions into the right simulation, run the 17 test questions. This should cost a few cents with Haiku, and prints the tokens it used at the end:

```bash
docker compose run --rm --user root -e RUN_AI_EVALS=1 app sh -c "pip install -q pytest && cd backend && python -m pytest -q -k claude_evals"
```

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Postgres for saved scenarios and questions. Without it they live in memory. |
| `ANTHROPIC_API_KEY` | Turns on Claude for questions. |
| `GROUNDS_MODEL` | Which Claude model answers (default `claude-haiku-5-5`). |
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
| `data/curated/jpj.yaml` | JPJ game day rules: lots, passes, shuttle, road works, remaining games |
| `web/engine/` | Runs the same Python model inside the browser for the server-free demo |
| `backend/grounds/live.py` | Live bus positions, the one observed layer |
| `backend/grounds/places.py` | Study spots, venue ranking, knowledge graph |
| `backend/grounds/agent/` | Claude tool loop and the rule-based fallback |
| `backend/tests/` | Model sanity checks, API tests, question evaluation set |

## How a plan is chosen

1. Simulate the game as it stands and add up **minutes lost per person**: walking in crowds, waiting for shuttles, leaving lots, sitting in traffic and hunting for a space.
2. Simulate each measure on its own, with the same random draws, so any difference comes from the measure.
3. Keep the best one, then try adding each of the others to it. Stop at three, or when the next saves under 5%.

This finds a good plan in about 15 runs instead of trying every combination. It can miss a pair that only works together.

Time fans choose to spend at the arena, such as staying for a program after the game or coming early, does not count as lost. Counting it would shrink or cancel what those two measures save.

## Staff planning

Select **I'm UVA staff → Budget and attendance scenarios**. The default recommendation above the panel is unconstrained. The panel runs only on request, through the same Python code in FastAPI and the demo worker.

- **Compare plans** starts from the original event and evaluates every combination of up to three eligible changes within your dollar, headcount and additional bus limits, including doing nothing. The lowest modeled delay wins, then lower spending, staff and bus counts break ties. Click **Show this plan on the map** to simulate it. Prices, staffing and fleet sizes are examples in `backend/grounds/planning.py`.
- **Test attendance** uses the plan on the map. It reruns the model at −10%, −5%, baseline, +5% and +10% attendance, clipping to the large-event range and JPJ seating capacity for in-capacity games. Duplicate counts are removed. This is a sensitivity range. It has no statistical coverage guarantee. Each attendance count uses the model's usual reproducible random seed.
- Passes are assumed for 40% of arriving cars at JPJ and 20% at other large events with reserved lots. Pass holders try reserved lots first. Remaining demand uses public lots. Empty reserved spaces stay unavailable to the general public. The model does not assign individual permits to particular lots or infer student or accessible parking eligibility.

## Field validation

1. Before tipoff, set the game conditions and download a forecast from the staff panel. Archive the original file with the date and event. The exported time is when the file was saved.
2. Create a blank observation sheet using Python from the repository root.

   ```bash
   python pipeline/validate_forecast.py forecast.json > observations.csv
   ```

3. Enter observed minutes and a source (date, observer or agency, sampling method and sample size). Leave unknowns blank. Use a single row per metric and location.

   | Metric | Measurement |
   |---|---|
   | fill_minute | First time a lot reaches 97% of available spaces, in local minutes since midnight. Enter `never` only if monitored throughout. |
   | walk_minutes | Uncongested walking time from the lot to the venue gate under the chosen weather conditions |
   | wait_minutes | Average postgame wait for the named shuttle line |
   | clear_minutes | Minutes from event end until 95% of departing cars have cleared the network |

4. Compare the frozen predictions with measurements.

   ```bash
   python pipeline/validate_forecast.py forecast.json observations.csv > comparison.csv
   ```

The report flags false alarms and missed fills separately from numerical errors. Keep calibration games separate from validation games. Test fixtures are synthetic and provide no evidence of forecast accuracy.

## Public backend

The Docker image serves the React production build and FastAPI together. It accepts `PORT` (default 8000). Use the included `render.yaml` with Render Blueprints on the branch containing these changes. It requests one free web service with manual deploys, one simulation slot, a bounded memory cache and no paid AI or database. Check `/api/health` and run a custom game after deployment. The free service may need to wake up. Without Postgres, cached scenarios and share links can expire on eviction or restart. Keep credentials out of the web build.

The image build prepares scheduled games and common campus traffic patterns for clear weather, rain and snow. A custom game reuses the matching background and computes event traffic and queues with the requested settings. Unmatched backgrounds are calculated on demand.

In staff mode, `POST /api/advice/stream` returns a progress event before each trial, each single change as it completes, then the final recommendation. The best single change shown during the search can differ from the final combination. Retry can reuse completed trials while they remain cached. Clients that only need the final response can use `POST /api/advice`.

## What's real and what's estimated

| Real | Estimated |
|---|---|
| Buildings, paths, roads, stops, lots ([Overture Maps](https://overturemaps.org), includes OpenStreetMap) | How full buildings are |
| Bus paths, stops and running times ([UVA's bus tracker](https://uva.transloc.com)), and frequency ([UVA Transit](https://parking.virginia.edu/transitroutes)) | Purple Line frequency |
| Scott Stadium, Shannon Library and Emmet/Ivy Garage capacity | Every other capacity, from mapped area |
| JPJ capacity, which lots need passes, and the game schedule (sources in `data/curated/jpj.yaml`) | Attendance at games not yet played |
| Football game-day lots and shuttle routes ([Virginia Athletics](https://virginiasports.com/football-gameday-parking)) | Shuttle fleet size, how people travel, where cars come from |

One outside check so far: the model puts about 37,000 people on Grounds on a weekday morning, and [UVA's 2019 transport plan](https://officearchitect.virginia.edu/sites/officearchitect/files/2021-01/UVATPPlan2019.pdf) counts about 38,300. Bus ridership is tuned to match the 10,100 riders a day [UVA counted in 2024](https://staffsenate.virginia.edu/sites/g/files/jsddwu1001/files/2024-10/P&T%20101%20OCT%202024.pdf), so that match is not evidence the model is right. Crowd and traffic forecasts have not been compared with a real game.

## Tests

```bash
cd backend && pytest                       # add TEST_DATABASE_URL to cover Postgres
RUN_AI_EVALS=1 pytest -k claude_evals      # same questions through Claude; costs money
```

For end-to-end tests, start the full app on port 8000, then run the following in a second terminal. To test the browser demo instead, set `GROUNDS_URL` to its local address. The browser workflow tests both modes with no recorded runs in the worker test.

```bash
cd web
npm ci
npx playwright install chromium
npm run test:e2e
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
python pipeline/fetch_overture.py && python pipeline/fetch_buses.py && python pipeline/build_campus.py
```

The saved bus routes are from December 28, 2026, when the Silver, Green and Gold Lines were on detour. Fetch them again when the detours end.

Map data © Overture Maps Foundation and OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
