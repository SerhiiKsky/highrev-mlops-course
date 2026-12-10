"""The live API in Lab 11: batches, serving dates, the prediction log and /metrics."""

import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from lab07.contracts import FEATURES, MAX_BATCH_ROWS
from lab07.live_api import Metrics, create_app

DAY = {"X-Serving-Date": "2026-09-30"}
CUSTOMER = {
    "pages_visited": 5,
    "age_first_order": 32,
    "gender": "F",
    "campaign": True,
    "ip_address_country": "Poland",
    "browser": "Firefox",
    "os": "Linux",
}
LOG_KEYS = ["ts", "request_id", "model_version", "registry_version", *FEATURES]
LOG_KEYS.append("probability_high_revenue")


class FakePredictor:
    """Probability = pages_visited / 1000, so each row has its own recognisable answer."""

    def __init__(self):
        self.calls = 0
        self.before_answer = lambda: None

    def predict_proba(self, frame):
        assert list(frame.columns) == FEATURES
        self.calls += 1
        self.before_answer()
        positive = frame["pages_visited"].astype(float) / 1000
        return pd.DataFrame({0: 1 - positive, 1: positive})


def deploy(serving, version, **pointer):
    """Write what a deploy writes: the model folder's metadata and current.json."""
    folder = serving / "models" / version
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "lab07-model.json").write_text(json.dumps({"model_version": version}))
    pointer = {"model_version": version, "path": f"models/{version}", **pointer}
    (serving / "current.json").write_text(json.dumps(pointer))


def rows(count, first=0):
    return [
        {"request_id": f"row-{n}", "customer": {**CUSTOMER, "pages_visited": n}}
        for n in range(first, first + count)
    ]


def logged(serving, day="2026-09-30"):
    path = serving / "predictions" / f"{day}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def samples(client):
    """/metrics as {'name{labels}': value}, without the comment lines."""
    lines = client.get("/metrics").text.splitlines()
    return {
        name: float(value)
        for name, value in (line.rsplit(" ", 1) for line in lines if not line.startswith("#"))
    }


@pytest.fixture
def serving(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("STRICT_STARTUP", raising=False)
    return tmp_path


@pytest.fixture
def predictor():
    return FakePredictor()


@pytest.fixture
def empty_client(serving, predictor):
    """The API before any deploy: live, no model."""
    app = create_app(loader=lambda _: predictor, serving_dir=serving)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def client(serving, empty_client):
    deploy(serving, "example-v1", registry_version="1")
    assert empty_client.post("/admin/reload").status_code == 200
    return empty_client


# --- POST /predict/batch ---


def test_batch_answers_in_request_order_with_one_model_call(client, serving, predictor):
    batch = [rows(1, first=n)[0] for n in (30, 10, 20)]
    response = client.post("/predict/batch", json={"rows": batch}, headers=DAY)
    assert response.status_code == 200
    assert response.headers["X-Model-Version"] == "example-v1"
    assert response.json() == {
        "model_version": "example-v1",
        "predictions": [
            {"request_id": "row-30", "probability_high_revenue": 0.03},
            {"request_id": "row-10", "probability_high_revenue": 0.01},
            {"request_id": "row-20", "probability_high_revenue": 0.02},
        ],
    }
    assert predictor.calls == 1
    log = logged(serving)
    assert [entry["request_id"] for entry in log] == ["row-30", "row-10", "row-20"]
    assert [entry["probability_high_revenue"] for entry in log] == [0.03, 0.01, 0.02]


def test_largest_batch_is_accepted(client, serving):
    assert MAX_BATCH_ROWS == 256
    response = client.post("/predict/batch", json={"rows": rows(256)}, headers=DAY)
    assert response.status_code == 200
    assert len(response.json()["predictions"]) == len(logged(serving)) == 256


def changed_row(**changes):
    """Three rows, the middle one changed."""
    good = rows(3)
    return {"rows": [good[0], {**good[1], **changes}, good[2]]}


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"rows": []}, id="no rows"),
        pytest.param({"rows": rows(257)}, id="257 rows"),
        pytest.param({"rows": rows(2) + rows(1)}, id="duplicate id"),
        pytest.param({"rows": rows(1), "date": "2026-09-30"}, id="extra batch field"),
        pytest.param(changed_row(label=1), id="extra row field"),
        pytest.param(changed_row(request_id=""), id="empty id"),
        pytest.param(changed_row(request_id=None), id="null id"),
        pytest.param({"rows": [{"customer": CUSTOMER}]}, id="missing id"),
        pytest.param(changed_row(customer={**CUSTOMER, "high_revenue": 1}), id="extra feature"),
        pytest.param(changed_row(customer={**CUSTOMER, "campaign": "yes"}), id="bad campaign"),
        pytest.param(changed_row(customer={"pages_visited": 5}), id="missing features"),
    ],
)
def test_one_invalid_row_refuses_the_whole_batch(client, serving, predictor, body):
    client.post("/predict/batch", json={"rows": rows(1)}, headers=DAY)
    before = logged(serving)
    assert client.post("/predict/batch", json=body, headers=DAY).status_code == 422
    assert logged(serving) == before
    assert predictor.calls == 1


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e999", r'"\ud800"'])
def test_unserialisable_input_is_422_not_500(client, serving, value):
    # Python's JSON parser accepts these; echoing them in the answer would fail.
    customer = json.dumps(CUSTOMER).replace('"pages_visited": 5', f'"pages_visited": {value}')
    batch = f'{{"rows": [{{"request_id": "a", "customer": {customer}}}]}}'
    for path, body in (("/predict", customer), ("/predict/batch", batch)):
        response = client.post(path, content=body, headers=DAY)
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"][-1] == "pages_visited"
    assert logged(serving) == []


@pytest.mark.parametrize("pages", [1001, -1, None])
def test_one_invalid_probability_refuses_the_whole_batch(client, serving, pages):
    # pages_visited / 1000: above 1, below 0, and NaN for a missing value.
    client.post("/predict/batch", json={"rows": rows(1)}, headers=DAY)
    before = logged(serving)
    customer = {**CUSTOMER, "pages_visited": pages}
    body = changed_row(customer=customer)
    assert client.post("/predict/batch", json=body, headers=DAY).status_code == 503
    assert client.post("/predict", json=customer, headers=DAY).status_code == 503
    assert logged(serving) == before


def test_failed_prediction_is_503_and_not_logged(client, serving, predictor):
    def fail():
        raise RuntimeError("model broke")

    predictor.before_answer = fail
    assert client.post("/predict/batch", json={"rows": rows(2)}, headers=DAY).status_code == 503
    assert client.post("/predict", json=CUSTOMER, headers=DAY).status_code == 503
    assert not (serving / "predictions").exists()


def test_missing_answer_is_503_and_not_logged(client, serving, predictor, monkeypatch):
    one_row = pd.DataFrame({0: [0.5], 1: [0.5]})
    monkeypatch.setattr(predictor, "predict_proba", lambda frame: one_row)
    assert client.post("/predict/batch", json={"rows": rows(2)}, headers=DAY).status_code == 503
    assert not (serving / "predictions").exists()


def test_no_model_is_503_and_not_logged(empty_client, serving):
    assert empty_client.get("/health").json()["ready"] is False
    assert empty_client.get("/ready").status_code == 503
    response = empty_client.post("/predict/batch", json={"rows": rows(2)}, headers=DAY)
    assert response.status_code == 503
    assert empty_client.post("/predict", json=CUSTOMER, headers=DAY).status_code == 503
    assert not (serving / "predictions").exists()


def test_reload_during_a_batch_does_not_mix_versions(client, serving, predictor):
    deploy(serving, "example-v2", registry_version="2")
    predictor.before_answer = client.app.state.slot.load  # swaps the model mid-request
    response = client.post("/predict/batch", json={"rows": rows(3)}, headers=DAY)
    assert response.json()["model_version"] == response.headers["X-Model-Version"] == "example-v1"
    identities = {(entry["model_version"], entry["registry_version"]) for entry in logged(serving)}
    assert identities == {("example-v1", "1")}
    assert client.get("/health").json()["model_version"] == "example-v2"


def test_parallel_batches_stay_together_in_the_log(client, serving):
    def send(number):
        body = {"rows": rows(50, first=number * 50)}
        return client.post("/predict/batch", json=body, headers=DAY).status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(send, range(16))) == {200}
    ids = [int(entry["request_id"].removeprefix("row-")) for entry in logged(serving)]
    assert sorted(ids) == list(range(800))
    for start in range(0, 800, 50):
        assert ids[start : start + 50] == list(range(ids[start], ids[start] + 50))
    assert samples(client)['http_requests_total{endpoint="/predict/batch",status="200"}'] == 16


# --- the log record and the serving date ---


def test_single_and_batch_share_one_record_and_one_answer(client, serving):
    single = client.post("/predict", json=CUSTOMER, headers={**DAY, "X-Request-ID": "a"})
    assert single.json() == {"probability_high_revenue": 0.005, "model_version": "example-v1"}
    assert single.headers["X-Model-Version"] == "example-v1"
    body = {"rows": [{"request_id": "a", "customer": CUSTOMER}]}
    client.post("/predict/batch", json=body, headers=DAY)
    from_single, from_batch = logged(serving)
    assert list(from_single) == list(from_batch) == LOG_KEYS
    assert {**from_single, "ts": None} == {**from_batch, "ts": None}
    assert from_single["registry_version"] == "1"


def test_registry_version_may_be_null(client, serving):
    deploy(serving, "example-v2")
    client.post("/admin/reload")
    client.post("/predict", json=CUSTOMER, headers=DAY)
    (entry,) = logged(serving)
    assert list(entry) == LOG_KEYS
    assert (entry["model_version"], entry["registry_version"]) == ("example-v2", None)


@pytest.mark.parametrize("headers", [{}, {"X-Request-ID": ""}])
def test_missing_or_empty_request_id_is_logged_as_null(client, serving, headers):
    assert client.post("/predict", json=CUSTOMER, headers={**DAY, **headers}).status_code == 200
    assert logged(serving)[0]["request_id"] is None


def test_date_defaults_to_utc_today(client, serving, monkeypatch):
    monkeypatch.setattr("lab07.live_api._now", lambda: "2026-02-03T23:59:59+00:00")
    assert client.post("/predict", json=CUSTOMER).status_code == 200
    assert client.post("/predict/batch", json={"rows": rows(2)}).status_code == 200
    assert len(logged(serving, "2026-02-03")) == 3


@pytest.mark.parametrize(
    "value",
    ["", "2026-W40-4", "20260930", "2026-9-30", "2026-02-30", "2026-09-30T00", "../../x/..", "x"],
)
def test_invalid_date_is_refused_before_predicting(client, serving, predictor, value):
    headers = {"X-Serving-Date": value}
    assert client.post("/predict", json=CUSTOMER, headers=headers).status_code == 422
    body = {"rows": rows(2)}
    assert client.post("/predict/batch", json=body, headers=headers).status_code == 422
    assert predictor.calls == 0
    assert not (serving / "predictions").exists()


# --- GET /metrics ---


def test_metrics_count_requests_and_durations(client, serving):
    response = client.get("/metrics")
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert response.text.endswith("\n")
    for name, kind in (
        ("http_requests_total", "counter"),
        ("http_request_duration_seconds", "histogram"),
        ("model_info", "gauge"),
    ):
        assert f"# HELP {name} " in response.text
        assert f"# TYPE {name} {kind}\n" in response.text
    assert 'endpoint="/predict"' not in response.text

    client.post("/predict", json=CUSTOMER, headers=DAY)
    client.post("/predict", json=CUSTOMER, headers=DAY)
    client.post("/predict", json={}, headers=DAY)
    client.get("/predict")
    after = samples(client)
    assert after['http_requests_total{endpoint="/predict",status="200"}'] == 2
    assert after['http_requests_total{endpoint="/predict",status="422"}'] == 1
    assert after['http_requests_total{endpoint="/predict",status="405"}'] == 1

    name = "http_request_duration_seconds"
    prefix = f'{name}_bucket{{endpoint="/predict",le="'
    buckets = [value for key, value in after.items() if key.startswith(prefix)]
    assert buckets == sorted(buckets)  # cumulative
    assert after[f'{prefix}+Inf"}}'] == after[f'{name}_count{{endpoint="/predict"}}'] == 4
    assert after[f'{name}_sum{{endpoint="/predict"}}'] > 0


def test_duration_buckets_are_cumulative():
    metrics = Metrics()
    for seconds in (0.005, 0.3, 99):
        metrics.observe("/x", 200, seconds)
    text = metrics.render(None)
    for bound, count in (("0.005", 1), ("0.25", 1), ("0.5", 2), ("10.0", 2), ("+Inf", 3)):
        sample = f'http_request_duration_seconds_bucket{{endpoint="/x",le="{bound}"}} {count}\n'
        assert sample in text


def test_unknown_paths_share_one_label(client):
    for path in ("/a", "/b", '/c"d'):
        assert client.get(path).status_code == 404
    unknown = {key: value for key, value in samples(client).items() if 'status="404"' in key}
    assert unknown == {'http_requests_total{endpoint="other",status="404"}': 3}


def test_unhandled_exception_is_counted_as_500(client, serving):
    (serving / "predictions").write_text("a file where the log folder should be")
    assert client.post("/predict", json=CUSTOMER, headers=DAY).status_code == 500
    assert samples(client)['http_requests_total{endpoint="/predict",status="500"}'] == 1


def test_model_info_names_only_the_loaded_model(empty_client, serving):
    def model_info():
        return {k: v for k, v in samples(empty_client).items() if k.startswith("model_info")}

    assert model_info() == {}
    deploy(serving, "example-v1")
    empty_client.post("/admin/reload")
    assert model_info() == {'model_info{model_version="example-v1"}': 1}
    deploy(serving, "example-v2")
    empty_client.post("/admin/reload")
    assert model_info() == {'model_info{model_version="example-v2"}': 1}
    (serving / "current.json").write_text("{}")  # a refused reload keeps the old model
    assert empty_client.post("/admin/reload").status_code == 409
    assert model_info() == {'model_info{model_version="example-v2"}': 1}


def test_label_values_are_escaped():
    text = Metrics().render('a"b\\c\nd')
    assert 'model_info{model_version="a\\"b\\\\c\\nd"} 1\n' in text
