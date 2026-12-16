"""Send the quality of a served window to the Prometheus Pushgateway (Lab 11 demo, supplied).

Run it in the ``project`` job container after ``cycle.sh --source served <incident>``::

    python -m highrev.monitoring.push_quality --reports data/08_reporting/monitoring/served/concept

The API cannot report these numbers: it never sees a label. They exist only after the labels
arrived and the window was scored, so a finished job pushes them.

Each serving date is one group of the Pushgateway, ``job/highrev_quality/serving_date/<date>``.
A PUT replaces a group: pushing a window twice changes nothing. A date without a ROC AUC (no
labels yet) sends none, never 0.
"""

import argparse
import csv
import json
import math
import sys
import urllib.request
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

GATEWAY = "http://pushgateway:9091"
TIMEOUT_SECONDS = 10
GAUGES = {
    "highrev_quality_roc_auc": "ROC AUC of the served predictions; absent without labels.",
    "highrev_quality_drift_share": "Share of the feature columns that drifted.",
    "highrev_quality_matched_rows": "Logged predictions with a label.",
    "highrev_quality_unlabelled_rows": "Logged predictions with a request id but no label.",
    "highrev_quality_null_id_rows": "Logged predictions without a request id.",
}
COLUMNS = ["date", "status", "roc_auc", "model_version", "logged", "null_request_id", "unlabelled"]


class PushError(Exception):
    """A problem the user can fix; printed without a traceback."""


def read_window(reports: Path) -> list[dict]:
    """One dict per serving date: date, status, model_version and the gauge values."""
    path = reports / "scores.csv"
    if not path.is_file():
        raise PushError(f"No {path.as_posix()}: run cycle.sh --source served <incident> first")
    with path.open(encoding="utf-8", newline="") as file:
        table = csv.DictReader(file)
        rows, missing = list(table), [c for c in COLUMNS if c not in (table.fieldnames or [])]
    if missing:
        raise PushError(
            f"{path.as_posix()} has no column {', '.join(missing)}: push a window of "
            "cycle.sh --source served"
        )
    if not rows:
        raise PushError(f"{path.as_posix()} has no rows")
    window = []
    for row in rows:
        drift_path = reports / row["date"] / "drift.json"
        if not drift_path.is_file():
            raise PushError(f"No {drift_path.as_posix()}: run cycle.sh --source served again")
        try:
            drift = json.loads(drift_path.read_text(encoding="utf-8"))
            null_id, unlabelled = int(row["null_request_id"]), int(row["unlabelled"])
            matched = int(row["logged"]) - null_id - unlabelled
            roc_auc = float(row["roc_auc"] or "nan")  # an empty cell: not scored
            values = [roc_auc, float(drift["drift_share"]), matched, unlabelled, null_id]
        except (KeyError, TypeError, ValueError) as exc:
            where = f"{row['date']}, scores.csv or drift.json"
            raise PushError(f"{where}: bad or missing value ({exc})") from exc
        gauges = dict(zip(GAUGES, values, strict=True))
        if math.isnan(roc_auc):
            del gauges["highrev_quality_roc_auc"]
        window.append({**row, "gauges": gauges})
    return window


def exposition(model_version: str, gauges: dict) -> str:
    """The Prometheus text format: HELP, TYPE and one sample per gauge."""
    label = model_version.replace("\\", r"\\").replace('"', r"\"").replace("\n", r"\n")
    return "".join(
        f"# HELP {name} {GAUGES[name]}\n# TYPE {name} gauge\n"
        f'{name}{{model_version="{label}"}} {value}\n'
        for name, value in gauges.items()
    )


def put(url: str, text: str) -> None:
    headers = {"Content-Type": "text/plain; version=0.0.4"}
    try:
        request = urllib.request.Request(url, text.encode(), headers, method="PUT")
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):
            pass
    except HTTPError as error:
        reason = error.read().decode("utf-8", "replace").strip()[:200]
        raise PushError(f"HTTP {error.code}: {reason}") from error
    except (OSError, HTTPException, ValueError) as exc:  # refused, timed out, not a URL
        raise PushError(f"no answer from {url} ({exc}); is the demo stack running?") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m highrev.monitoring.push_quality",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--reports", required=True, type=Path, help="data/08_reporting/monitoring/served/<incident>"
    )
    parser.add_argument("--gateway", default=GATEWAY, help=f"default: {GATEWAY}")
    args = parser.parse_args(argv)
    try:
        window = read_window(args.reports)
        for day in window:
            date, gauges = day["date"], day["gauges"]
            group = f"/metrics/job/highrev_quality/serving_date/{quote(date, safe='')}"
            try:
                put(args.gateway.rstrip("/") + group, exposition(day["model_version"], gauges))
            except PushError as exc:
                raise PushError(f"{date}: {exc}") from exc
            roc_auc = gauges.get("highrev_quality_roc_auc")
            shown = f"none ({day['status']})" if roc_auc is None else f"{roc_auc:.3f}"
            share = gauges["highrev_quality_drift_share"]
            print(f"{date}: ROC AUC {shown}, drift share {share:.2f}", flush=True)
        print(f"{len(window)} serving dates pushed to {args.gateway}")
    except (PushError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
