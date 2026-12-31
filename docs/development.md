# Development guide

## Run without Docker

You need Python 3.13 and Node 22.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e "./backend[dev]"
(cd web && npm ci && npm run build)
uvicorn grounds.api:app --app-dir backend
```

For live reload, run `npm run dev` in `web/` alongside the API. To build the version that needs no server, see the top of `pipeline/record_demo.py`.

## Let Claude answer questions

Put an [API key](https://platform.claude.com/settings/keys) in a file called `.env` next to `docker-compose.yml`. Git ignores that file. Never commit the key.

```
ANTHROPIC_API_KEY=your key
```

Run `docker compose up --build` and ask something. The note under the answer names the model when Claude wrote it. If it says "built-in rules", `docker compose logs app` shows why.

The default model is `claude-haiku-5-5`, and a question should cost well under a cent. The 17 test questions check that Claude picks the right simulation. They should cost a few cents:

```bash
docker compose run --rm --user root -e RUN_AI_EVALS=1 app sh -c "pip install -q pytest && cd backend && python -m pytest -q -k claude_evals"
```

## Settings

| Variable | What it does |
|---|---|
| `ANTHROPIC_API_KEY` | Turns on Claude for questions. |
| `GROUNDS_MODEL` | Which Claude model answers (default `claude-haiku-5-5`). |
| `DATABASE_URL` | Postgres for saved scenarios and questions. Without it they live in memory. |
| `CACHE_ITEMS` | Results kept in memory without Postgres (default 200). |
| `SIM_SLOTS` | Simulations allowed at once per process (default 2). |
| `WARM=0` | Skips computing ordinary days at startup. |
| `TRUST_PROXY=1` | Reads visitor addresses from `X-Forwarded-For`. Set it only behind a proxy you trust. |

## Tests

```bash
cd backend && pytest                       # add TEST_DATABASE_URL to cover Postgres
```

For the browser tests, start the app on port 8000, then run these in a second terminal. Set `GROUNDS_URL` to test another address.

```bash
cd web
npm ci
npx playwright install chromium
npm run test:e2e
```

## Deploy

- **GitHub Pages:** the `demo` workflow rebuilds the browser demo on every push to `main`.
- **Render:** `render.yaml` sets up one free web service without Claude or a database. Deploys are manual. The free service sleeps when idle, and saved scenarios and share links can disappear when it restarts.

The Docker image computes the scheduled games while it builds, so they open quickly.

## Where things are

| Path | Contents |
|---|---|
| `pipeline/` | Downloads map data, builds the campus network and records the demo |
| `data/curated/` | Facts and judgements added by hand, with sources |
| `backend/grounds/simulate.py` | Events: parking, walking, shuttles, traffic and the recommended plan |
| `backend/grounds/planning.py` | Staff comparison within limits, attendance test, and example prices |
| `backend/grounds/baseline.py` | An ordinary day: occupancy, trips and buses |
| `backend/grounds/agent/` | Questions: the Claude tool loop and the built-in rules |
| `web/src/` | The page and the map |
| `web/engine/` | Runs the Python model inside the browser |

## Refresh the map

```bash
pip install -e "./backend[pipeline]"
python pipeline/fetch_overture.py && python pipeline/fetch_buses.py && python pipeline/build_campus.py
```

The saved bus routes are from December 28, 2026, when the Silver, Green and Gold Lines were on detour. Fetch them again when the detours end.
