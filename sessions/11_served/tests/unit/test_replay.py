"""Lab 11 replay client and simulate --start-date (supplied code).

Run: uv run --locked pytest tests/unit/test_replay.py -q

The client talks to a small HTTP server that answers and logs like lab07.live_api, so no
container and no model are needed.
"""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pandas as pd
import pytest
import yaml

from highrev.monitoring import CATEGORICAL, FEATURES, KEY, NUMERIC, TARGET, replay
from highrev.monitoring.__main__ import main as monitoring

ROOT = Path(__file__).resolve().parents[2]
DAY1, DAY2, DAY3 = "2026-10-01", "2026-10-02", "2026-10-03"
CUSTOMER = {
    "pages_visited": "8.0",
    "age_first_order": "31.126027397260277",  # pandas' default parser misreads the last digit
    "gender": "F",
    "campaign": "True",
    "ip_address_country": "Poland",
    "browser": "Chrome",
    "os": "Linux",
}


class FakeApi(ThreadingHTTPServer):
    """Answers and logs like lab07.live_api; ``faults`` maps a batch number to a fault."""

    def __init__(self, serving):
        super().__init__(("127.0.0.1", 0), Handler)
        self.logs = serving / "predictions"
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.ready = True
        self.batches = []  # (X-Serving-Date, rows) of every POST /predict/batch
        self.versions = {}  # batch number -> model version, "v1" if absent
        self.faults = {}  # batch number -> "503", "not logged", "dropped" or "hangs"
        self.released = threading.Event()  # ends a "hangs"

    def lines(self, date):
        text = (self.logs / f"{date}.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body, **headers):
        content = json.dumps(body).encode()
        self.send_response(status)
        for name, value in {"Content-Length": len(content), **headers}.items():
            self.send_header(name.replace("_", "-"), str(value))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        assert self.path == "/ready"
        if self.server.ready:
            self.answer(200, {"ready": True})
        else:
            self.answer(503, {"ready": False, "error": "nothing deployed yet"})

    def do_POST(self):
        api = self.server
        rows = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["rows"]
        date = self.headers["X-Serving-Date"]
        api.batches.append((date, rows))
        number = len(api.batches)
        errors = [
            {"type": "missing", "loc": ["body", "rows", n, "customer", name], "msg": "Required"}
            for n, row in enumerate(rows)
            for name in FEATURES
            if name not in row["customer"]
        ]
        if self.path != "/predict/batch" or errors:
            return self.answer(422, {"detail": errors})
        fault, version = api.faults.get(number), api.versions.get(number, "v1")
        if fault == "503":
            return self.answer(503, {"detail": "Model prediction failed"})
        if fault != "not logged":
            api.logs.mkdir(exist_ok=True)
            with (api.logs / f"{date}.jsonl").open("a", encoding="utf-8") as log:
                for row in rows:
                    entry = {"request_id": row["request_id"], "model_version": version}
                    log.write(json.dumps({**entry, **row["customer"]}) + "\n")
        if fault == "dropped":
            return None  # the connection closes without an answer
        if fault == "hangs":
            api.released.wait(10)
        return self.answer(200, {"model_version": version}, X_Model_Version=version)


@pytest.fixture
def api(tmp_path, monkeypatch):
    serving = tmp_path / "serving"
    serving.mkdir()
    server = FakeApi(serving)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    monkeypatch.setenv("API_URL", server.url)
    monkeypatch.setenv("SERVING_DIR", str(serving))
    yield server
    server.released.set()
    server.shutdown()
    thread.join()
    server.server_close()


def day(date, n=3):
    """One serving.csv as text columns, so a test controls exactly what the file holds."""
    frame = pd.DataFrame([CUSTOMER] * n)
    frame.insert(0, KEY, [f"{date}-{i}" for i in range(n)])
    frame.insert(0, "date", date)
    return frame


def write_stream(tmp_path, days):
    stream = tmp_path / "stream"
    for date, frame in days.items():
        (stream / date).mkdir(parents=True)
        frame.to_csv(stream / date / "serving.csv", index=False)
    return stream


def run(stream, *args):
    return replay.main(["--stream", str(stream), *args])


# --- what is sent ----------------------------------------------------------------------


def test_each_date_is_sent_in_order_in_chunks_and_logged(api, tmp_path, capsys):
    stream = write_stream(tmp_path, {DAY2: day(DAY2, 10), DAY1: day(DAY1, 300)})
    assert run(stream) == 0
    assert [(date, len(rows)) for date, rows in api.batches] == [
        (DAY1, 256),
        (DAY1, 44),
        (DAY2, 10),
    ]
    assert [line["request_id"] for line in api.lines(DAY1)] == [f"{DAY1}-{i}" for i in range(300)]
    assert capsys.readouterr().out.splitlines() == [
        f"{DAY1}: 300 sent, 300 logged, model v1",
        f"{DAY2}: 10 sent, 10 logged, model v1",
    ]


def test_values_keep_their_type_and_precision(api, tmp_path):
    frame = day(DAY1)
    frame.loc[1, "campaign"] = "False"
    frame.loc[2, FEATURES] = None
    assert run(write_stream(tmp_path, {DAY1: frame})) == 0
    first, second, third = (row["customer"] for row in api.batches[0][1])
    assert first == {
        **CUSTOMER,
        "pages_visited": 8.0,
        "age_first_order": 31.126027397260277,
        "campaign": True,
    }
    assert first["campaign"] is True and second["campaign"] is False
    assert third == dict.fromkeys(FEATURES)


def test_a_value_of_the_wrong_type_is_left_for_the_api_to_reject(api, tmp_path):
    frame = day(DAY1)
    frame.loc[0, ["pages_visited", "campaign"]] = ["many", "yes"]
    run(write_stream(tmp_path, {DAY1: frame}))
    customer = api.batches[0][1][0]["customer"]
    assert customer["pages_visited"] == "many" and customer["campaign"] == "yes"


def test_a_dropped_column_reaches_the_api_as_a_missing_key(api, tmp_path, capsys):
    days = {DAY1: day(DAY1), DAY2: day(DAY2, 300).drop(columns="browser"), DAY3: day(DAY3)}
    assert run(write_stream(tmp_path, days)) == 1
    assert [date for date, _ in api.batches] == [DAY1, DAY2]
    assert all("browser" not in row["customer"] for row in api.batches[1][1])
    error = capsys.readouterr().err
    assert f"{DAY2}: HTTP 422" in error and "browser" in error
    assert "0 of 300 rows" in error and f"{DAY1}.jsonl" in error
    assert len(error) < 500  # not the API's 256 errors


def test_the_api_option_wins_over_the_environment(api, tmp_path, monkeypatch):
    monkeypatch.setenv("API_URL", "http://127.0.0.1:1")
    assert run(write_stream(tmp_path, {DAY1: day(DAY1)}), "--api", api.url + "/") == 0


def test_batch_limit_equals_the_api_contract():
    contracts = (ROOT / "lab07" / "lab07" / "contracts.py").read_text(encoding="utf-8")
    limit = re.search(r"^MAX_BATCH_ROWS = (\d+)", contracts, re.MULTILINE)
    assert replay.MAX_BATCH_ROWS == int(limit.group(1))


# --- refused before anything is sent ---------------------------------------------------


def changed(column, value):
    frame = day(DAY2)
    frame.loc[1, column] = value
    return frame


@pytest.mark.parametrize(
    ("second_day", "message"),
    [
        pytest.param(day(DAY2).drop(columns=KEY), f"no {KEY} column", id="no id column"),
        pytest.param(changed(KEY, None), KEY, id="missing id"),
        pytest.param(changed(KEY, f"{DAY2}-0"), KEY, id="duplicated id"),
        pytest.param(day(DAY2).drop(columns="date"), "no date column", id="no date column"),
        pytest.param(changed("date", DAY1), "date", id="another date"),
        pytest.param(changed("date", None), "date", id="missing date"),
        pytest.param(day(DAY2, 0), "no rows", id="no rows"),
    ],
)
def test_a_bad_day_is_refused_before_the_first_is_sent(api, tmp_path, capsys, second_day, message):
    assert run(write_stream(tmp_path, {DAY1: day(DAY1), DAY2: second_day})) == 1
    error = capsys.readouterr().err
    assert DAY2 in error and message in error
    assert api.batches == []


def test_a_stream_without_dated_folders_is_refused(api, tmp_path, capsys):
    assert run(tmp_path / "absent") == 1
    assert "No stream folder" in capsys.readouterr().err
    (tmp_path / "empty").mkdir()
    assert run(tmp_path / "empty") == 1
    assert "No YYYY-MM-DD/serving.csv" in capsys.readouterr().err


def test_logged_dates_are_refused_and_kept(api, tmp_path, capsys):
    stream = write_stream(tmp_path, {date: day(date) for date in (DAY1, DAY2, DAY3)})
    api.logs.mkdir()
    for date in (DAY2, DAY3):
        (api.logs / f"{date}.jsonl").write_text("{}\n", encoding="utf-8")
    assert run(stream) == 1
    error = capsys.readouterr().err
    assert f"{DAY2}, {DAY3}" in error and DAY1 not in error and "--start-date" in error
    assert api.batches == [] and api.lines(DAY2) == [{}]


@pytest.mark.parametrize("value", [None, "", "absent"])
def test_without_a_serving_folder_nothing_is_sent(api, tmp_path, monkeypatch, capsys, value):
    monkeypatch.chdir(tmp_path)
    if value is None:
        monkeypatch.delenv("SERVING_DIR")
    else:
        monkeypatch.setenv("SERVING_DIR", value)
    assert run(write_stream(tmp_path, {DAY1: day(DAY1)})) == 1
    assert "SERVING_DIR" in capsys.readouterr().err
    assert api.batches == []


def test_an_api_that_is_not_ready_gets_nothing(api, tmp_path, monkeypatch, capsys):
    stream = write_stream(tmp_path, {DAY1: day(DAY1)})
    api.ready = False
    assert run(stream) == 1
    error = capsys.readouterr().err
    assert "not ready" in error and "HTTP 503: nothing deployed yet" in error
    assert run(stream, "--api", "http://127.0.0.1:1") == 1  # nothing listens there
    assert "not ready" in capsys.readouterr().err
    monkeypatch.delenv("API_URL")
    assert run(stream) == 1
    assert "API_URL" in capsys.readouterr().err
    assert api.batches == []


# --- stopped on the way ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "reason", "logged"),
    [
        ("503", "HTTP 503: Model prediction failed", 256),
        ("dropped", "no answer", 300),
        ("hangs", "no answer", 300),
    ],
)
def test_a_failed_batch_stops_the_replay(api, tmp_path, monkeypatch, capsys, fault, reason, logged):
    monkeypatch.setattr(replay, "TIMEOUT_SECONDS", 1)
    days = {DAY1: day(DAY1), DAY2: day(DAY2, 300), DAY3: day(DAY3)}
    api.faults[3] = fault  # the second batch of the second day
    assert run(write_stream(tmp_path, days)) == 1
    assert len(api.batches) == 3  # no retry, no later date
    output = capsys.readouterr()
    assert output.out == f"{DAY1}: 3 sent, 3 logged, model v1\n"
    assert f"{DAY2}: {reason}" in output.err and f"{logged} of 300 rows" in output.err
    assert "out of serving/predictions/" in output.err
    assert f"{DAY1}.jsonl, {DAY2}.jsonl" in output.err and DAY3 not in output.err


def test_nothing_to_move_when_the_first_batch_fails(api, tmp_path, capsys):
    api.faults[1] = "503"
    assert run(write_stream(tmp_path, {DAY1: day(DAY1)})) == 1
    error = capsys.readouterr().err
    assert "0 of 3 rows" in error and "out of serving/predictions/" not in error


def test_rows_missing_from_the_log_are_an_error(api, tmp_path, capsys):
    api.faults[2] = "not logged"
    assert run(write_stream(tmp_path, {DAY1: day(DAY1, 300), DAY2: day(DAY2)})) == 1
    output = capsys.readouterr()
    assert output.out == "" and f"{DAY1}: " in output.err and "256 of 300 rows" in output.err
    assert len(api.batches) == 2


def test_several_model_versions_in_a_date_are_printed_not_refused(api, tmp_path, capsys):
    api.versions = {2: "v2", 3: "v2"}
    assert run(write_stream(tmp_path, {DAY1: day(DAY1, 300), DAY2: day(DAY2)})) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"{DAY1}: 300 sent, 300 logged, model v1, v2",
        f"{DAY2}: 3 sent, 3 logged, model v2",
    ]


# --- simulate --start-date -------------------------------------------------------------


@pytest.fixture
def simulate(tmp_path, monkeypatch):
    """Run the simulate command in a small project; return {date: {file name: text}}."""
    parameters = {
        "batch_rows": 20,
        "days": 4,
        "incident_start_day": 3,
        "seed": 7,
        "roc_auc_floor": 0.65,
        "parametric_k": 2.0,
        "drift_threshold": dict.fromkeys(FEATURES, 0.1),
        "open_domain_columns": [],
    }
    (tmp_path / "conf" / "base").mkdir(parents=True)
    (tmp_path / "conf" / "base" / "parameters.yml").write_text(
        yaml.safe_dump({"monitoring": parameters}), encoding="utf-8"
    )
    pool = pd.DataFrame({KEY: [f"row-{i}" for i in range(60)]})
    pool[NUMERIC] = [[i, i + 0.5] for i in range(60)]
    pool[CATEGORICAL] = [[f"{column}-{i % 5}" for column in CATEGORICAL] for i in range(60)]
    pool[TARGET] = [i % 4 == 0 for i in range(60)]
    (tmp_path / "comparison" / "training-input").mkdir(parents=True)
    pool.to_csv(tmp_path / "comparison" / "training-input" / "validation.csv", index=False)
    monkeypatch.chdir(tmp_path)

    def command(out, *args, incident="concept"):
        out = f"data/05_serving/{out}"
        options = ["--comparison", "comparison", "--incident", incident, "--out", out]
        assert monitoring(["simulate", *options, *args]) == 0
        files = sorted(Path(out, incident).glob("*/*.csv"))
        days = {path.parent.name: {} for path in files}
        for path in files:
            days[path.parent.name][path.name] = path.read_text(encoding="utf-8")
        return days

    return command


def test_start_date_shifts_only_the_dates(simulate):
    default = simulate("default")
    assert list(default) == [f"2026-10-0{n}" for n in (1, 2, 3, 4)]
    assert simulate("explicit", "--start-date", "2026-10-01") == default
    shifted = simulate("shifted", "--start-date", "2026-10-30")
    assert list(shifted) == ["2026-10-30", "2026-10-31", "2026-11-01", "2026-11-02"]
    for (old, before), (new, after) in zip(default.items(), shifted.items(), strict=True):
        assert {name: text.replace(old, new) for name, text in before.items()} == after


def test_the_incident_starts_on_the_same_day_number(simulate):
    start = ("--start-date", "2026-10-11")
    concept, none = simulate("a", *start), simulate("a", *start, incident="none")
    changed_dates = [date for date in none if concept[date] != none[date]]
    assert changed_dates == ["2026-10-13", "2026-10-14"]  # incident_start_day is 3


@pytest.mark.parametrize("value", ["2026-02-30", "11.10.2026", "tomorrow"])
def test_an_invalid_start_date_is_refused(simulate, capsys, value):
    with pytest.raises(SystemExit) as stopped:
        simulate("bad", "--start-date", value)
    assert stopped.value.code == 2
    assert "expected YYYY-MM-DD" in capsys.readouterr().err
    assert not Path("data").exists()
