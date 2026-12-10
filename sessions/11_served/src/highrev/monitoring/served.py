"""Score the predictions the API really served, once their labels arrive (Lab 11).

Run it in the ``project`` job container, which sets ``SERVING_DIR``::

    python -m highrev.monitoring.served join --labels data/05_serving/lab09/none
    python -m highrev.monitoring.served collect --labels data/05_serving/lab09/none \\
        --out data/05_serving/served/none
    python -m highrev.monitoring validate --comparison /run/comparison \\
        --stream data/05_serving/served/none
    python -m highrev.monitoring.served score --stream data/05_serving/served/none

- ``join`` compares the API's log ``$SERVING_DIR/predictions/<date>.jsonl`` with the labels
  (``reality.csv``) of each date and prints the counts. It writes nothing.
- ``collect`` freezes the log into a stream that ``validate`` can read: ``serving.csv`` (all
  logged rows), ``predictions.csv`` (what the API answered) and ``reality.csv`` per date.
- ``score`` writes ``scores.csv`` with the columns of ``lab07.score_batches`` and the counts of
  the join. It loads no model: the probabilities are the logged ones.

You implement two functions, ``join_labels`` and ``window_model``; everything else is supplied.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
from sklearn.metrics import accuracy_score, roc_auc_score

from highrev.monitoring import DATE, FEATURES, KEY, TARGET
from highrev.monitoring.__main__ import MonitoringError, reports_for
from highrev.monitoring.retrain import IDENTITY
from highrev.monitoring.validate import stream_dates, write_json

PROBABILITY = "probability_high_revenue"
PREDICTION = ["request_id", "ts", "model_version", PROBABILITY]
TEXT = dict.fromkeys(["request_id", "ts", "model_version"], "str")
# The columns of lab07/lab07/score_batches.py, then the counts. Keep both lists identical.
METRICS = ["n", "roc_auc", "accuracy", "mean_probability", "positive_rate"]
COUNTS = ["logged", "null_request_id", "unlabelled", "unmatched"]
COLUMNS = [DATE, "status", *METRICS, *IDENTITY, *COUNTS]


# ------------------------------------------------------------------------ TODO 1 of 2
def join_labels(log: pd.DataFrame, reality: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Join the logged predictions of one serving date to the labels that arrived later.

    Inputs, both for the same date (a ``row_id`` is unique only within a date):
    ``log``, one row per prediction with ``request_id`` (text, or missing when the caller
    sent none), ``ts``, ``model_version`` and ``probability_high_revenue``; and
    ``reality`` with ``date``, ``row_id`` (text) and ``high_revenue`` (0 or 1).

    Contract (the tests and the supplied commands rely on it). Return ``(joined, counts)``:

    * ``joined``: only the logged rows whose ``request_id`` is not missing and equals a
      ``row_id``, with the columns of ``log`` and ``high_revenue`` as an int;
    * ``counts``, a dict of plain Python ints:
      ``logged`` (all rows of ``log``), ``matched`` (rows of ``joined``),
      ``null_request_id`` (logged without an id), ``unlabelled`` (logged with an id that
      has no label) and ``unmatched`` (labels without a logged prediction), so that
      ``logged = matched + null_request_id + unlabelled`` and
      ``len(reality) = matched + unmatched``.

    Raise ``ValueError`` if a ``request_id`` occurs more than once in ``log`` or a ``row_id``
    more than once in ``reality``; the message says how many rows repeat an earlier id in
    each. Missing ids do not count as duplicates of each other.

    Never fill in a missing label or probability, and do not modify the inputs. No match at
    all is not an error: ``joined`` is then empty.

    Useful: ``isna``/``notna``, ``duplicated``, ``merge`` (``left_on``, ``right_on``, ``how``).
    Careful: ``duplicated`` and ``merge`` treat missing values as equal to each other.
    """
    raise NotImplementedError("TODO 1: join_labels")


# ------------------------------------------------------------------------ TODO 2 of 2
def window_model(log: pd.DataFrame) -> str:
    """Return the one ``model_version`` that answered every request of one serving date.

    ``log`` is the same frame as in ``join_labels``. A metric belongs to one model, so:

    * an empty ``log`` raises ``ValueError``;
    * more than one ``model_version`` raises ``ValueError``, however few rows the others
      have. The message names each version with its number of rows and its first and last
      ``ts`` (ISO text in UTC, so the smallest text is the earliest time).

    Useful: ``unique``; ``groupby`` with ``agg`` (``size``, ``min``, ``max``).
    """
    raise NotImplementedError("TODO 2: window_model")


# --------------------------------------------------------------------------- supplied
def read_log(path: Path) -> pd.DataFrame:
    """One date of the API's log. ``json.loads`` keeps every id and number as logged (the
    pandas JSON reader can change the last digit)."""
    rows = []
    with path.open("rb") as lines:
        for number, line in enumerate(lines, start=1):
            try:
                record = json.loads(line)
                row = {name: record[name] for name in [*PREDICTION, *FEATURES]}
                texts = [row["ts"], row["model_version"]]
                if row["request_id"] is not None:
                    texts.append(row["request_id"])
                if not all(isinstance(text, str) and text for text in texts):
                    raise ValueError("ts, model_version and request_id must be text")
                if not 0 <= row[PROBABILITY] <= 1:  # NaN fails too
                    raise ValueError(f"{PROBABILITY} must be between 0 and 1")
            except (ValueError, LookupError, TypeError) as exc:
                raise MonitoringError(
                    f"{path.as_posix()}, line {number} is not a prediction record ({exc!r})"
                ) from exc
            rows.append(row)
    if not rows:
        raise MonitoringError(f"{path.as_posix()} has no rows")
    return pd.DataFrame(rows, columns=[*PREDICTION, *FEATURES]).astype(TEXT)


def read_text(path: Path, columns: list[str]) -> pd.DataFrame:
    """CSV columns as text, exactly as written: the ids ``007`` and ``NA`` stay what they are."""
    try:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    except ValueError as exc:  # an empty or broken file
        raise MonitoringError(f"{path.as_posix()}: {exc}") from exc
    missing = [column for column in columns if column not in frame]
    if missing:
        raise MonitoringError(f"{path.as_posix()} has no column {', '.join(missing)}")
    return frame[columns]


def read_predictions(path: Path) -> pd.DataFrame:
    """``predictions.csv`` as the frame that ``read_log`` returned, without the features."""
    if not path.is_file():
        raise MonitoringError(f"No {path.as_posix()}: --stream must be a folder made by collect.")
    frame = read_text(path, PREDICTION)
    frame["request_id"] = frame["request_id"].mask(frame["request_id"] == "")
    return frame.astype({PROBABILITY: float})


def read_labels(path: Path, date: str) -> pd.DataFrame:
    """One date's ``reality.csv``. No file means that no label has arrived: no rows."""
    columns = [DATE, KEY, TARGET]
    frame = read_text(path, columns) if path.is_file() else pd.DataFrame(columns=columns, dtype=str)
    wrong = (frame[KEY] == "") | (frame[DATE] != date) | ~frame[TARGET].isin(["0", "1"])
    if wrong.any():
        raise MonitoringError(
            f"{path.as_posix()}, row {wrong.idxmax() + 1}: every row needs a {KEY}, "
            f"the {DATE} {date} and {TARGET} 0 or 1"
        )
    return frame.astype({TARGET: "int64"})


def print_join(labels: Path, logs: Path) -> None:
    """Print the counts of ``join_labels`` for each date of the labels stream."""
    for date in stream_dates(labels):
        path = logs / f"{date}.jsonl"
        if not path.is_file():
            print(f"{date}: no log, the API answered no request for this date")
            continue
        log, reality = read_log(path), read_labels(labels / date / "reality.csv", date)
        try:
            _, counts = join_labels(log, reality)
        except ValueError as exc:
            raise MonitoringError(f"{date}: {exc}") from exc
        names = ["logged", "matched", "null_request_id", "unlabelled", "unmatched"]
        print(f"{date}: " + ", ".join(f"{name} {counts[name]}" for name in names))


def collect(labels: Path, out: Path, logs: Path) -> None:
    """Write the served stream ``out``: read and check everything, then write and rename."""
    if out.exists():
        raise MonitoringError(
            f"{out.as_posix()} already exists and is not collected again. Inspect it before you "
            f"remove anything. To keep it, choose another --out {out.parent.as_posix()}/<new-name>."
        )
    days, no_traffic = {}, []
    for date in stream_dates(labels):
        path, reality = logs / f"{date}.jsonl", labels / date / "reality.csv"
        if path.is_file():
            read_labels(reality, date)  # refuse bad labels before they are frozen
            days[date] = read_log(path)
        elif reality.is_file():
            no_traffic.append(date)
    if not days:
        raise MonitoringError(
            f"No date of {labels.as_posix()} is logged in {logs}: replay it first."
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}-", suffix=".tmp", dir=out.parent))
    try:
        for date, log in days.items():
            folder = staging / date
            folder.mkdir()
            log = log.assign(**{DATE: date, KEY: log["request_id"]})
            for name, columns in (
                ("serving.csv", [DATE, KEY, *FEATURES]),
                ("predictions.csv", [DATE, *PREDICTION]),
            ):
                log[columns].to_csv(folder / name, index=False, lineterminator="\n")
            if (labels / date / "reality.csv").is_file():
                shutil.copyfile(labels / date / "reality.csv", folder / "reality.csv")
        rows = {date: len(log) for date, log in days.items()}
        write_json(staging / "collect.json", {"rows": rows, "labels_without_traffic": no_traffic})
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    for date, count in rows.items():
        print(f"{date}: {count} rows")
    if no_traffic:
        print(f"Labels without traffic: {', '.join(no_traffic)}")
    print(f"Wrote {out.as_posix()}")


def code_and_data(root: Path) -> dict:
    """``git_commit`` and ``data_hash`` as in ``lab07.score_batches.model_identity``."""
    try:
        command = ["git", "rev-parse", "HEAD"]
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True)
        commit = done.stdout.strip() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    pointer = root / "data" / "01_raw.dvc"
    text = pointer.read_text(encoding="utf-8") if pointer.is_file() else ""
    match = re.search(r"^\s*-?\s*md5:\s*(\S+)\s*$", text, re.MULTILINE)
    return {"git_commit": commit, "data_hash": match.group(1) if match else "unknown"}


def protocol_id(serving: Path, version: str) -> str:
    """The Lab 06 partitions the served model was trained on, from its own metadata."""
    path = serving / "models" / version / "lab07-model.json"
    if not path.is_file():
        raise MonitoringError(f"No {path.as_posix()}: the log names a model that is not there.")
    metadata = json.loads(path.read_text(encoding="utf-8"))
    if metadata.get("model_version") != version or not metadata.get("protocol_id"):
        raise MonitoringError(f"{path.as_posix()} must name {version} and its protocol_id")
    return str(metadata["protocol_id"])


def score_logged(joined: pd.DataFrame) -> dict:
    """The metrics of ``lab07.score_batches.score_batch``, from the logged probabilities."""
    labels, probability = joined[TARGET], joined[PROBABILITY].to_numpy(dtype=float)
    return {
        "n": len(joined),
        "roc_auc": float(roc_auc_score(labels, probability)),
        "accuracy": float(accuracy_score(labels, (probability >= 0.5).astype("int64"))),
        "mean_probability": float(probability.mean()),
        "positive_rate": float(labels.mean()),
    }


def score(root: Path, stream: Path, serving: Path) -> None:
    """Write ``scores.csv``, one row per date; a refused date stops it before it writes."""
    if not stream.is_dir():
        raise MonitoringError(f"No served stream {stream.as_posix()}: run collect first.")
    reports, dates = reports_for(root, stream), stream_dates(stream)
    schema_ok = {
        path.parent.name: json.loads(path.read_text(encoding="utf-8")).get("ok") is True
        for path in reports.glob("*/schema.json")
    }
    if not schema_ok:
        where = reports.relative_to(root).as_posix()
        raise MonitoringError(f"No <date>/schema.json under {where}: run validate first.")
    same, rows = code_and_data(root), []
    for date in dates:
        log = read_predictions(stream / date / "predictions.csv")
        reality = read_labels(stream / date / "reality.csv", date)
        try:
            version = window_model(log)
            joined, counts = join_labels(log, reality)
        except ValueError as exc:
            raise MonitoringError(f"{date}: {exc}. Nothing was written.") from exc
        metrics = {}  # a skipped date has no metrics: empty cells, never 0
        if not schema_ok.get(date):  # as in score_batches, also when validate left no verdict
            status = "skipped: schema"
        elif joined.empty:
            status = "skipped: no labels"
        elif joined[TARGET].nunique() == 1:
            status = "skipped: one class"  # ROC AUC is undefined
        else:
            status, metrics = "scored", score_logged(joined)
        model = {"model_version": version, "protocol_id": protocol_id(serving, version)}
        rows.append({DATE: date, "status": status, **metrics, **model, **same, **counts})
    table = pd.DataFrame(rows, columns=COLUMNS).astype({"n": "Int64"})
    target = reports / "scores.csv"
    staging = target.with_name("scores.csv.tmp")
    table.to_csv(staging, index=False, lineterminator="\n")
    os.replace(staging, target)
    shown = table[[DATE, "status", *METRICS, *COUNTS]].astype(object)
    print(shown.where(shown.notna(), "").to_string(index=False))
    models = ", ".join(table["model_version"].unique())
    print(f"Model {models}; wrote {target.relative_to(root).as_posix()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m highrev.monitoring.served",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    join_parser = commands.add_parser("join", help="print the counts of the join; write nothing")
    collect_parser = commands.add_parser("collect", help="freeze the log into a served stream")
    for command in (join_parser, collect_parser):
        command.add_argument(
            "--labels", required=True, type=Path, help="data/05_serving/lab09/<incident>"
        )
    collect_parser.add_argument(
        "--out", required=True, type=Path, help="new folder data/05_serving/served/<incident>"
    )
    score_parser = commands.add_parser("score", help="write scores.csv from the served stream")
    score_parser.add_argument(
        "--stream", required=True, type=Path, help="data/05_serving/served/<incident>"
    )
    args = parser.parse_args(argv)
    root, serving = Path.cwd().resolve(), os.environ.get("SERVING_DIR")
    try:
        if not serving or not Path(serving).is_dir():
            raise MonitoringError("SERVING_DIR must be the API's serving folder")
        logs = Path(serving) / "predictions"
        if args.command == "join":
            print_join(args.labels, logs)
        elif args.command == "collect":
            reports_for(root, args.out)  # refuse a stream outside data/05_serving
            collect(args.labels, args.out, logs)
        else:
            score(root, args.stream, Path(serving))
    except (MonitoringError, NotImplementedError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
