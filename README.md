# Grounds

A campus digital twin of the University of Virginia that simulates basketball game days at John Paul Jones Arena (JPJ): where people park, which roads and paths back up, and which changes would help most.

**[Open the demo](https://omersnl.github.io/grounds/)**. It runs in your browser, with nothing to install.

For the SMU game on January 2, with 14,000 people expected, the model estimates each fan loses **30.2 minutes** to traffic, lines and crowds. Its recommended plan is a program after the final buzzer, extra campus lots, and opening doors earlier. That cuts the estimate to **13.5 minutes**.

Before the plan:

<img width="800" alt="Map of the roads around JPJ before the recommended plan" src="https://github.com/user-attachments/assets/b10d3ae3-e71f-4ead-9054-085e5411e9de" />

After the plan:

<img width="800" alt="Map of the roads around JPJ after the recommended plan" src="https://github.com/user-attachments/assets/512f8002-23bb-435e-bae9-12137a5c28f2" />

**These are model estimates, not live counts, and they have not been checked against a real game.** Grounds is an independent student project, not affiliated with UVA.

## What you can do

- **Pick a game**, or change its crowd, tipoff, weather and road closures, and watch driving, walking and parking on a 3D map.
- **Choose who you are.** Fans get advice on where to park and when to arrive and leave. UVA staff get a tested plan for running the event.
- **Compare plans** as staff, within limits on money, people and buses, and test how a plan holds up if attendance is 10% higher or lower. The prices and staffing levels are examples.
- **Ask a question** in plain English. The demo answers with built-in rules. With an API key, Claude picks which simulation to run and explains the result.

## How it works

```
map data + hand-checked facts ─► campus network ─► simulation (Python, FastAPI) ─► 3D map (React, deck.gl)
                                                        ▲
                                 question ─► Claude or built-in rules
```

1. **Simulate the game.** Fans are spread across lots, paths, shuttles and roads. Crowded routes slow down, so some people switch to others.
2. **Add up the time lost** per person: slow walking, shuttle waits, leaving lots, traffic and hunting for a space. Extra time fans choose to spend at the arena doesn't count.
3. **Test each change alone**, with the same random draws, so any difference comes from the change.
4. **Build the plan.** Keep the best change, then try adding the others. Stop at three, or when the next one would save under 5%. This takes about 10 runs. It can miss a pair of changes that only works together.

The demo runs the same Python model inside the browser, so it needs no server. Claude chooses and explains simulations, but the model does the forecasting.

## What's real and what's estimated

| Real | Estimated |
|---|---|
| Buildings, paths, roads and lots ([Overture Maps](https://overturemaps.org), includes OpenStreetMap) | How full buildings are, and most building and lot capacities |
| Bus routes, stops and running times ([UVA's bus tracker](https://uva.transloc.com)), and most service frequencies ([UVA Transit](https://parking.virginia.edu/transitroutes)) | Shuttle fleet sizes and Purple Line frequency |
| JPJ capacity, lot rules and game schedule ([sources](data/curated/jpj.yaml)) | Attendance, how people travel, and how many cars have a parking pass |

There has been one outside check so far. The model puts about 37,000 people on Grounds on a weekday, and [UVA's 2019 transport plan](https://officearchitect.virginia.edu/sites/officearchitect/files/2021-01/UVATPPlan2019.pdf) counts about 38,300. The [field validation guide](docs/field-validation.md) explains how to compare a forecast with a real game.

## Run it yourself

With Docker installed:

```bash
git clone https://github.com/omersnl/grounds.git
cd grounds
docker compose up --build
```

Then open http://localhost:8000. The [development guide](docs/development.md) covers running without Docker, turning on Claude, tests and deployment.

## Scaling

- **Now:** one server. Identical scenarios run once and are saved, and scheduled games are computed ahead of time.
- **More visitors:** put a CDN in front of saved results, add servers that share one Postgres database, and move the rate limiter to Redis.
- **More simulation:** move it to a queue with its own workers, so a rush of new scenarios can't slow page loads.
- **More campuses:** load a different set of campus data for each school.

Map data © Overture Maps Foundation and OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
