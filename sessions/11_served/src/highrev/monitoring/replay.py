"""Send a simulated stream through the live prediction API (Lab 11, supplied).

Run it in the ``project`` job container, which sets ``API_URL`` and ``SERVING_DIR``::

    python -m highrev.monitoring.replay --stream data/05_serving/lab09/none

Each day's ``serving.csv`` goes to ``POST /predict/batch`` under its own date
(``X-Serving-Date``) with ``request_id`` = ``row_id``. The API appends its answers to
``$SERVING_DIR/predictions/<date>.jsonl``: monitoring can then read what the service
really answered. The labels (``reality.csv``) are not sent.

The API appends, so sending a date twice would count its customers twice. The client
therefore refuses a stream with a date that is already logged (give every scenario its
own dates with ``simulate --start-date``) and never retries: a batch that got no answer
may still have been logged.
"""

import argparse
import json
import os
import sys
import urllib.request
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

import pandas as pd

from highrev.monitoring import DATE, FEATURES, KEY, NUMERIC
from highrev.monitoring.validate import stream_dates

# Lab 11 batch limit (lab07/lab07/contracts.py). Keep both values identical.
MAX_BATCH_ROWS = 256
TIMEOUT_SECONDS = 60


class ReplayError(Exception):
    """A problem the student can fix; printed without a traceback."""


def json_value(column: str, text):
    """One CSV cell as the API expects it. A value that does not fit stays text: the API
    decides what to reject, not this client."""
    if pd.isna(text):
        return None
    if column == "campaign":
        return {"True": True, "False": False}.get(text, text)
    if column in NUMERIC:
        try:
            return float(text)  # exact; the default parser of read_csv can change the last digit
        except ValueError:
            return text
    return text


def read_day(stream: Path, date: str) -> list[dict]:
    """The rows of one day in the form of ``POST /predict/batch``, after checking the file."""
    path = stream / date / "serving.csv"
    frame = pd.read_csv(path, dtype=str)
    for column in (DATE, KEY):
        if column not in frame:
            raise ReplayError(f"{path.as_posix()} has no {column} column")
    if frame.empty:
        raise ReplayError(f"{path.as_posix()} has no rows")
    if (frame[DATE] != date).any():
        raise ReplayError(f"{path.as_posix()}: every {DATE} must be {date}, like the folder")
    if frame[KEY].isna().any() or frame[KEY].duplicated().any():
        raise ReplayError(f"{path.as_posix()} needs a unique, non-missing {KEY}")
    # A dropped column stays a missing key, so that the API sees the schema break.
    features = [column for column in FEATURES if column in frame]
    return [
        {
            "request_id": row[KEY],
            "customer": {name: json_value(name, row[name]) for name in features},
        }
        for row in frame.to_dict("records")
    ]


def short_reason(body: bytes) -> str:
    """The API's explanation in one line; of a long 422 only the first error."""
    text = body.decode("utf-8", "replace")
    try:
        answer = json.loads(text)
        reason = answer.get("detail") or answer.get("error") or text
        if isinstance(reason, list):
            where = ".".join(str(part) for part in reason[0]["loc"])
            reason = f"{where}: {reason[0]['msg']} (first of {len(reason)} errors)"
    except (ValueError, AttributeError, LookupError, TypeError):  # not an answer of our API
        reason = text
    return str(reason)[:200]


def call(url: str, body: dict | None = None, headers: dict | None = None):
    """GET, or POST a JSON body; return the response headers. Anything but a 200 raises."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, headers or {})
    try:
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                status, answer = response.status, response.read()
        except HTTPError as error:
            status, answer = error.code, error.read()
    except (OSError, HTTPException) as exc:  # refused, timed out, closed without an answer
        raise ReplayError(f"no answer from {url} ({exc})") from exc
    if status != 200:
        raise ReplayError(f"HTTP {status}: {short_reason(answer)}")
    return response.headers


def count_lines(log: Path) -> int:
    if not log.exists():
        return 0
    with log.open(encoding="utf-8") as lines:
        return sum(1 for _ in lines)


def replay(stream: Path, api: str, logs: Path) -> None:
    """Check everything, then send the stream date by date; stop at the first problem."""
    days = {date: read_day(stream, date) for date in stream_dates(stream)}
    files = {date: logs / f"{date}.jsonl" for date in days}
    logged = [date for date in days if files[date].exists()]
    if logged:
        raise ReplayError(
            f"already logged in serving/predictions/: {', '.join(logged)}. Nothing was sent. "
            "Replay a stream simulated with another --start-date. (Only if an earlier replay of "
            "this stream stopped halfway: move its files out of that folder and start again.)"
        )
    try:
        call(f"{api}/ready")
    except ReplayError as exc:
        raise ReplayError(f"the API is not ready, nothing was sent: {exc}") from exc

    for date, rows in days.items():
        versions = {}  # a dict keeps the order in which the versions answered
        headers = {"Content-Type": "application/json", "X-Serving-Date": date}
        try:
            for start in range(0, len(rows), MAX_BATCH_ROWS):
                batch = {"rows": rows[start : start + MAX_BATCH_ROWS]}
                answer = call(f"{api}/predict/batch", batch, headers)
                versions[str(answer["X-Model-Version"])] = True
            count = count_lines(files[date])
            if count != len(rows):
                raise ReplayError("the log does not match; is SERVING_DIR the API's folder?")
        except ReplayError as exc:
            count = count_lines(files[date])
            message = f"{date}: {exc}\n{count} of {len(rows)} rows of this date are logged so far."
            written = [file.name for file in files.values() if file.exists()]
            if written:
                message += (
                    " Before you replay this stream again, move these files out of "
                    f"serving/predictions/: {', '.join(written)}"
                )
            raise ReplayError(message) from exc
        # flush: show each date when it is done, also when the output is piped
        print(f"{date}: {len(rows)} sent, {count} logged, model {', '.join(versions)}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m highrev.monitoring.replay",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--stream", required=True, type=Path, help="data/05_serving/<x>/<incident>")
    parser.add_argument("--api", default=os.environ.get("API_URL"), help="default: $API_URL")
    args = parser.parse_args(argv)
    serving = os.environ.get("SERVING_DIR")
    try:
        if not args.api:
            raise ReplayError("no API address: set API_URL or pass --api")
        if not serving or not Path(serving).is_dir():
            raise ReplayError(
                "SERVING_DIR must be the API's serving folder: without its prediction log "
                "the client cannot see which dates were already sent"
            )
        replay(args.stream, args.api.rstrip("/"), Path(serving) / "predictions")
    except (ReplayError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
