"""Compare an exported forecast with observations without rerunning the model."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path


def predictions(snapshot):
    values = {("clear_minutes", "event"): snapshot["metrics"]["clear_minutes"]}
    for lot in snapshot["lots"]:
        values["fill_minute", lot["id"]] = lot["full_minute"]
        values["walk_minutes", lot["id"]] = lot["walk_minutes"]
    for line in snapshot["shuttles"]:
        values["wait_minutes", line["name"]] = line["after"]["wait_avg"]
    return values


def compare(snapshot, observations):
    values = predictions(snapshot)
    seen = set()
    for row in observations:
        key = row["metric"], row["location"]
        if key not in values or key in seen or row["forecast"] != snapshot["id"]:
            raise ValueError(f"Unknown, duplicate or mismatched observation: {key}")
        seen.add(key)
        raw = row["observed"].strip()
        if not raw:
            continue
        if not row["source"].strip():
            raise ValueError(f"Document the observation source for {key}")
        pred = values[key]
        if raw == "never" and key[0] == "fill_minute":
            yield [*key, pred if pred is not None else "never", raw, "", "match" if pred is None else "false alarm"]
            continue
        actual = float(raw)
        if not math.isfinite(actual) or actual < 0:
            raise ValueError(f"Invalid measurement for {key}")
        if pred is None:
            yield [*key, "never", actual, "", "missed fill"]
        else:
            yield [*key, pred, actual, round(abs(pred - actual), 2), "compared"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("observations", type=Path, nargs="?")
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    writer = csv.writer(sys.stdout)
    if not args.observations:
        writer.writerow(["forecast", "metric", "location", "observed", "source"])
        for metric, location in predictions(snapshot):
            writer.writerow([snapshot["id"], metric, location, "", ""])
        return
    with args.observations.open(newline="", encoding="utf-8-sig") as f:
        rows = list(compare(snapshot, csv.DictReader(f)))
    if not rows:
        parser.error("No observations yet. Blank cells are unmeasured.")
    writer.writerow(["metric", "location", "predicted", "observed", "absolute_error_minutes", "status"])
    writer.writerows(rows)


if __name__ == "__main__":
    main()
