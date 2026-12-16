"""Lab 11 demo: the quality push and the Grafana dashboard that shows it (supplied code).

Run: uv run --locked pytest tests/unit/test_push_quality.py -q

The client talks to a small HTTP server that keeps groups like a Pushgateway, so no
container is needed.
"""

import csv
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from highrev.monitoring import push_quality

ROOT = Path(__file__).resolve().parents[2]
DAY1, DAY2, DAY3 = "2026-10-11", "2026-10-12", "2026-10-13"
SCORE = {
    "status": "scored",
    "n": "490",
    "roc_auc": "0.8031010536398467",
    "model_version": "lab07-v2",
    "logged": "500",
    "null_request_id": "3",
    "unlabelled": "7",
    "unmatched": "10",
}


class FakeGateway(ThreadingHTTPServer):
    """A PUT replaces the whole group (its URL path), as in the Pushgateway."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.requests = []  # (method, path) in order
        self.groups = {}  # path -> text
        self.refuse = None  # a path that gets a 400


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_PUT(self):
        gateway, text = self.server, self.rfile.read(int(self.headers["Content-Length"])).decode()
        gateway.requests.append((self.command, self.path))
        refused = self.path == gateway.refuse
        if not refused:
            gateway.groups[self.path] = text
        self.send_response(400 if refused else 200)
        self.end_headers()
        self.wfile.write(b"text format parsing error\nline 2" if refused else b"")


@pytest.fixture
def gateway():
    server = FakeGateway()
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield server
    server.shutdown()
    thread.join()
    server.server_close()


def write_reports(folder, days):
    """``days``: {date: changes to SCORE}; every date also gets a drift.json."""
    for date in days:
        (folder / date).mkdir(parents=True, exist_ok=True)
        drift = {"date": date, "columns": {}, "drifted": ["os"], "drift_share": 1 / 7}
        (folder / date / "drift.json").write_text(json.dumps(drift), encoding="utf-8")
    rows = [{"date": date, **SCORE, **changes} for date, changes in days.items()]
    with (folder / "scores.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return folder


def push(reports, gateway):
    return push_quality.main(["--reports", str(reports), "--gateway", gateway.url + "/"])


def group(date):
    return f"/metrics/job/highrev_quality/serving_date/{date}"


def samples(text):
    """{metric name: value}, only of sample lines."""
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    return {line.split("{")[0]: float(line.rsplit(" ", 1)[1]) for line in lines}


# --- what is sent ----------------------------------------------------------------------


def test_one_put_per_serving_date(gateway, tmp_path, capsys):
    assert push(write_reports(tmp_path, {DAY1: {}, DAY2: {"roc_auc": "0.57"}}), gateway) == 0
    assert gateway.requests == [("PUT", group(DAY1)), ("PUT", group(DAY2))]
    assert samples(gateway.groups[group(DAY1)]) == {
        "highrev_quality_roc_auc": 0.8031010536398467,
        "highrev_quality_drift_share": 1 / 7,
        "highrev_quality_matched_rows": 490,
        "highrev_quality_unlabelled_rows": 7,
        "highrev_quality_null_id_rows": 3,
    }
    assert samples(gateway.groups[group(DAY2)])["highrev_quality_roc_auc"] == 0.57
    output = capsys.readouterr().out
    assert DAY1 in output and "0.803" in output and "2 serving dates" in output


def test_every_gauge_has_help_type_and_the_model_version(gateway, tmp_path):
    assert push(write_reports(tmp_path, {DAY1: {}}), gateway) == 0
    text = gateway.groups[group(DAY1)]
    assert text.endswith("\n")
    lines = text.splitlines()
    assert len(lines) == 3 * len(push_quality.GAUGES)
    for name, (help_line, type_line, sample) in zip(
        push_quality.GAUGES, zip(*[iter(lines)] * 3, strict=True), strict=True
    ):
        assert help_line.startswith(f"# HELP {name} ")
        assert type_line == f"# TYPE {name} gauge"
        assert sample.startswith(f'{name}{{model_version="lab07-v2"}} ')


def test_a_second_push_replaces_the_first(gateway, tmp_path):
    assert push(write_reports(tmp_path, {DAY1: {}, DAY2: {}}), gateway) == 0
    first = dict(gateway.groups)
    assert push(tmp_path, gateway) == 0
    assert gateway.groups == first
    # Another model: still one group for the date.
    assert push(write_reports(tmp_path, {DAY1: {"model_version": "v3"}}), gateway) == 0
    assert list(gateway.groups) == [group(DAY1), group(DAY2)]
    assert "lab07-v2" not in gateway.groups[group(DAY1)]


@pytest.mark.parametrize("missing", ["", "nan"])
def test_a_missing_roc_auc_is_not_sent(gateway, tmp_path, capsys, missing):
    no_labels = {"status": "skipped: no labels", "n": "", "roc_auc": missing, "unlabelled": "497"}
    assert push(write_reports(tmp_path, {DAY1: no_labels}), gateway) == 0
    text = gateway.groups[group(DAY1)]
    assert "roc_auc" not in text
    assert samples(text)["highrev_quality_matched_rows"] == 0  # a count of 0 is a fact
    assert samples(text)["highrev_quality_unlabelled_rows"] == 497
    assert "skipped: no labels" in capsys.readouterr().out


def test_label_values_are_escaped(gateway, tmp_path):
    assert push(write_reports(tmp_path, {DAY1: {"model_version": 'a"b\\c\nd'}}), gateway) == 0
    assert r'{model_version="a\"b\\c\nd"}' in gateway.groups[group(DAY1)]


def test_the_default_gateway_is_the_compose_service():
    compose = yaml.safe_load((ROOT / "compose.monitoring.yaml").read_text(encoding="utf-8"))
    assert push_quality.GATEWAY == "http://pushgateway:9091"
    assert "127.0.0.1:9091:9091" in compose["services"]["pushgateway"]["ports"]


# --- errors: a short message, exit 1, no traceback -------------------------------------


def test_reports_are_checked_before_anything_is_sent(gateway, tmp_path, capsys):
    assert push(tmp_path / "absent", gateway) == 1
    assert "scores.csv" in capsys.readouterr().err
    write_reports(tmp_path, {DAY1: {}, DAY2: {}})
    (tmp_path / DAY2 / "drift.json").unlink()
    assert push(tmp_path, gateway) == 1
    assert f"{DAY2}/drift.json" in capsys.readouterr().err
    (tmp_path / DAY2 / "drift.json").write_text("{}", encoding="utf-8")
    assert push(tmp_path, gateway) == 1
    error = capsys.readouterr().err
    assert DAY2 in error and "drift_share" in error
    write_reports(tmp_path, {DAY1: {}, DAY2: {"roc_auc": "good"}})
    assert push(tmp_path, gateway) == 1
    error = capsys.readouterr().err
    assert DAY2 in error and "good" in error
    assert gateway.requests == []


def test_a_simulated_window_has_no_counts(gateway, tmp_path, capsys):
    write_reports(tmp_path, {DAY1: {}})
    scores = tmp_path / "scores.csv"
    text = scores.read_text(encoding="utf-8")
    scores.write_text(text.replace("logged", "other"), encoding="utf-8")
    assert push(tmp_path, gateway) == 1
    error = capsys.readouterr().err
    assert "logged" in error and "--source served" in error
    scores.write_text(text.splitlines()[0] + "\n", encoding="utf-8")
    assert push(tmp_path, gateway) == 1
    assert "no rows" in capsys.readouterr().err
    assert gateway.requests == []


def test_a_refused_push_stops(gateway, tmp_path, capsys):
    gateway.refuse = group(DAY2)
    assert push(write_reports(tmp_path, {DAY1: {}, DAY2: {}, DAY3: {}}), gateway) == 1
    assert len(gateway.requests) == 2
    error = capsys.readouterr().err
    assert f"{DAY2}: HTTP 400: text format parsing error" in error and "Traceback" not in error


@pytest.mark.parametrize("url", ["http://127.0.0.1:1", "pushgateway:9091", "http://bad host"])
def test_no_gateway_is_a_short_error(tmp_path, capsys, url):
    write_reports(tmp_path, {DAY1: {}})
    assert push_quality.main(["--reports", str(tmp_path), "--gateway", url]) == 1
    error = capsys.readouterr().err
    assert error.startswith("error: ") and url in error and len(error) < 400


# --- the dashboard ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def panels():
    path = ROOT / "monitoring" / "grafana" / "dashboard.json"
    return json.loads(path.read_text(encoding="utf-8"))["panels"]


def queries(panels):
    return [target["expr"] for panel in panels for target in panel.get("targets", [])]


def test_the_dashboard_uses_only_exported_metrics(panels):
    api = (ROOT / "lab07" / "lab07" / "live_api.py").read_text(encoding="utf-8")
    duration = "http_request_duration_seconds"
    exported = {"http_requests_total", "model_info", duration}
    assert all(f'"{name}"' in api or f"# HELP {name} " in api for name in exported)
    exported |= {f"{duration}_bucket", *push_quality.GAUGES}
    words = {"sum", "by", "le", "or", "NaN", "min_over_time", "histogram_quantile", "label_replace"}
    used = set()
    for query in queries(panels):
        # without strings, {selectors} and [ranges]
        bare = re.sub(r'"(\\.|[^"\\])*"|\{[^}]*\}|\[[^]]*\]', " ", query)
        used |= set(re.findall(r"[a-zA-Z_]\w*", bare)) - words
    assert used <= exported
    assert set(push_quality.GAUGES) <= used  # everything that is pushed is also shown


def test_the_service_row_counts_only_predictions(panels):
    for query in queries(panels):
        # "0 * sum(all requests)" only stands for a count of 0
        counted = re.sub(r"0 \* sum( by \(le\) )?\(http_\w+\)", "", query)
        for after in re.findall(r"http_[a-z_]+(.{0,24})", counted):
            assert after.startswith('{endpoint=~"/predict.*"')


def test_roc_auc_turns_red_below_the_floor_of_the_parameters(panels):
    parameters = yaml.safe_load((ROOT / "conf/base/parameters.yml").read_text(encoding="utf-8"))
    floor = parameters["monitoring"]["roc_auc_floor"]
    shown = [p for p in panels if any("highrev_quality_roc_auc" in q for q in queries([p]))]
    assert shown
    for panel in shown:
        steps = panel["fieldConfig"]["defaults"]["thresholds"]["steps"]
        colours = [(step["color"], step["value"]) for step in steps]
        assert colours == [("red", None), ("green", floor)]
        assert f"floor {floor}" in panel["title"]
