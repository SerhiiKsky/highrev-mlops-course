"""The system's prediction service: the Lab 07 contract, a swappable model, a request log.

Differences from ``lab07.api`` (which still serves the baked Render image):

* The model comes from the serving folder, chosen by ``$SERVING_DIR/current.json``
  that a deploy writes (by hand in Lab 09; from a registry alias once Lab 10 adds
  one). No MLflow client here: the API keeps serving if MLflow is down.
* Running, live and ready are different. The process starts without a model (live,
  not ready) and ``/ready`` answers 503 until a model is loaded. Set
  ``STRICT_STARTUP=1`` to exit instead when no model loads.
* ``POST /admin/reload`` loads the pointer again. A model that fails to load is
  refused and the previous one keeps serving.
* ``POST /predict/batch`` (Lab 11) scores up to ``MAX_BATCH_ROWS`` customers with one
  model in one call. All or nothing: one invalid row refuses the batch. The bodies of
  ``POST /predict`` are unchanged from Lab 07.
* Every prediction is appended to ``$SERVING_DIR/predictions/<date>.jsonl`` with the
  model version and the caller's request id (``X-Request-ID``, or ``request_id`` of a
  batch row): the raw material for monitoring served traffic. ``<date>`` is the
  ``X-Serving-Date`` header, or today in UTC.
* ``GET /metrics`` (Lab 11) reports request counts, durations and the loaded model to
  Prometheus. Service health only: the API never sees labels, so it cannot know how
  good its predictions are.
"""

import json
import math
import os
import threading
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from lab07.api import Customer, Prediction
from lab07.contracts import FEATURES, MAX_BATCH_ROWS

# Upper bounds of the duration histogram, in seconds (the usual Prometheus defaults).
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, math.inf)


class BatchRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=1)
    customer: Customer


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[BatchRow] = Field(min_length=1, max_length=MAX_BATCH_ROWS)

    @field_validator("rows")
    @classmethod
    def unique_request_ids(cls, rows):
        if len({row.request_id for row in rows}) < len(rows):
            raise ValueError("request_id must be unique within a batch")
        return rows


class RowPrediction(BaseModel):
    request_id: str
    probability_high_revenue: float


class BatchPrediction(BaseModel):
    model_version: str
    predictions: list[RowPrediction]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def serving_date(x_serving_date: str | None = Header(default=None)) -> str:
    """The date a request is logged under. It names a file, so only YYYY-MM-DD passes."""
    if x_serving_date is None:
        return _now()[:10]
    try:
        # fromisoformat also reads 20260930 and 2026-W40-3: compare with the one form we want.
        valid = date.fromisoformat(x_serving_date).isoformat() == x_serving_date
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(status_code=422, detail="X-Serving-Date must be a date, YYYY-MM-DD")
    return x_serving_date


def log_record(ts: str, request_id: str | None, identity: dict, features: dict, probability: float):
    """One line of the prediction log, the same for /predict and /predict/batch."""
    return {
        "ts": ts,
        "request_id": request_id,
        "model_version": identity["model_version"],
        "registry_version": identity["registry_version"],
        **features,
        "probability_high_revenue": probability,
    }


def _default_loader(model_dir: Path):
    from autogluon.tabular import TabularPredictor

    return TabularPredictor.load(str(model_dir))


class ModelSlot:
    """The one loaded model and its identity; swapped under a lock."""

    def __init__(self, serving_dir: Path, loader):
        self.serving_dir = serving_dir
        self.loader = loader
        self.lock = threading.Lock()
        self.predictor = None
        self.identity: dict = {}
        self.error: str | None = None

    def load(self) -> dict:
        pointer_path = self.serving_dir / "current.json"
        if not pointer_path.is_file():
            raise FileNotFoundError(f"No {pointer_path}: nothing deployed yet")
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        model_dir = self.serving_dir / pointer["path"]
        metadata = json.loads((model_dir / "lab07-model.json").read_text(encoding="utf-8"))
        if metadata.get("model_version") != pointer.get("model_version"):
            raise ValueError(
                f"Pointer names {pointer.get('model_version')} but {model_dir} holds "
                f"{metadata.get('model_version')}"
            )
        predictor = self.loader(model_dir)
        identity = {
            "model_version": pointer["model_version"],
            "registry_version": pointer.get("registry_version"),
            "data_hash": pointer.get("data_hash"),
            "loaded_at": _now(),
        }
        with self.lock:
            self.predictor, self.identity, self.error = predictor, identity, None
        return identity


def _sample(name: str, value: float, **labels) -> str:
    """One Prometheus line: name{label="value",...} value."""
    pairs = []
    for label, text in labels.items():
        text = str(text).replace("\\", r"\\").replace('"', r"\"").replace("\n", r"\n")
        pairs.append(f'{label}="{text}"')
    return f"{name}{{{','.join(pairs)}}} {value}"


class Metrics:
    """Request counts and durations since the process started, as Prometheus text."""

    def __init__(self):
        self.lock = threading.Lock()
        self.requests = Counter()  # (endpoint, status) -> requests
        self.buckets = Counter()  # (endpoint, upper bound) -> requests at most this slow
        self.seconds = Counter()  # endpoint -> total duration

    def observe(self, endpoint: str, status: int, seconds: float) -> None:
        with self.lock:
            self.requests[endpoint, status] += 1
            self.seconds[endpoint] += seconds
            for bound in BUCKETS:
                self.buckets[endpoint, bound] += seconds <= bound

    def render(self, model_version: str | None) -> str:
        lines = [
            "# HELP http_requests_total Requests answered, by route and status code.",
            "# TYPE http_requests_total counter",
        ]
        duration = "http_request_duration_seconds"
        with self.lock:
            for (endpoint, status), count in sorted(self.requests.items()):
                lines.append(
                    _sample("http_requests_total", count, endpoint=endpoint, status=status)
                )
            lines += [
                f"# HELP {duration} Time to answer a request, by route.",
                f"# TYPE {duration} histogram",
            ]
            for endpoint, total in sorted(self.seconds.items()):
                for bound in BUCKETS:
                    le = "+Inf" if bound == math.inf else bound
                    count = self.buckets[endpoint, bound]
                    lines.append(_sample(f"{duration}_bucket", count, endpoint=endpoint, le=le))
                lines.append(_sample(f"{duration}_sum", total, endpoint=endpoint))
                lines.append(_sample(f"{duration}_count", count, endpoint=endpoint))
        lines += [
            "# HELP model_info The loaded model; no sample when none is loaded.",
            "# TYPE model_info gauge",
        ]
        if model_version is not None:
            lines.append(_sample("model_info", 1, model_version=model_version))
        return "\n".join(lines) + "\n"


def create_app(loader=None, serving_dir: Path | None = None):
    slot = ModelSlot(
        Path(serving_dir or os.environ.get("SERVING_DIR", "/serving")), loader or _default_loader
    )
    log_lock = threading.Lock()
    metrics = Metrics()

    @asynccontextmanager
    async def lifespan(app):
        try:
            slot.load()
        except Exception as exc:  # noqa: BLE001 - reported on /health, never hidden
            slot.error = f"{type(exc).__name__}: {exc}"
            if os.environ.get("STRICT_STARTUP") == "1":
                raise
        yield

    app = FastAPI(title="HighRev system API", lifespan=lifespan)
    app.state.slot = slot

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        status = 500  # what the client gets if the endpoint raises
        start = time.perf_counter()
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            # Only our own routes become labels: callers can invent any number of paths.
            path = request.scope["path"]
            endpoint = path if path in {route.path for route in app.routes} else "other"
            metrics.observe(endpoint, status, time.perf_counter() - start)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        """FastAPI's 422 without the rejected input: a NaN in it cannot be sent as JSON (500)."""
        errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
        return Response(
            json.dumps({"detail": errors}), status_code=422, media_type="application/json"
        )

    @app.api_route("/", methods=["GET", "HEAD"])
    def index():
        return {"service": "HighRev prediction API", "docs": "/docs", "health": "/health"}

    @app.get("/health")
    def health():
        """Liveness plus identity: the process answers, and says what it serves."""
        return {
            "status": "live",
            "ready": slot.predictor is not None,
            **slot.identity,
            "source_revision": os.environ.get("SOURCE_REVISION", "local"),
            "error": slot.error,
        }

    @app.get("/ready")
    def ready(response: Response):
        """Readiness: a model is loaded and can answer /predict."""
        if slot.predictor is None:
            response.status_code = 503
            return {"ready": False, "error": slot.error}
        return {"ready": True, **slot.identity}

    @app.post("/admin/reload")
    def reload(x_admin_token: str | None = Header(default=None)):
        expected = os.environ.get("ADMIN_TOKEN")
        if expected and x_admin_token != expected:
            raise HTTPException(status_code=403, detail="Wrong or missing X-Admin-Token")
        before = dict(slot.identity)
        try:
            after = slot.load()
        except Exception as exc:  # noqa: BLE001
            slot.error = f"reload refused: {type(exc).__name__}: {exc}"
            raise HTTPException(
                status_code=409,
                detail={"error": slot.error, "still_serving": before.get("model_version")},
            ) from exc
        return {"before": before.get("model_version"), "after": after["model_version"], **after}

    @app.get("/metrics")
    def prometheus_metrics():
        return Response(
            metrics.render(slot.identity.get("model_version")),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    def predict_and_log(customers: list[Customer], request_ids: list[str | None], day: str):
        """Score all customers with one model in one call; log all of them or none."""
        with slot.lock:
            predictor, identity = slot.predictor, dict(slot.identity)
        if predictor is None:
            raise HTTPException(status_code=503, detail="No model loaded")
        features = [customer.model_dump() for customer in customers]
        frame = pd.DataFrame(features, columns=FEATURES)
        try:
            probabilities = [float(value) for value in predictor.predict_proba(frame)[1]]
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Model prediction failed") from exc
        if len(probabilities) != len(customers):
            raise HTTPException(status_code=503, detail="Model did not answer every row")
        if not all(0 <= probability <= 1 for probability in probabilities):  # NaN fails too
            raise HTTPException(status_code=503, detail="Model returned invalid probability")
        ts = _now()
        lines = [
            json.dumps(log_record(ts, request_id, identity, row, probability)) + "\n"
            for request_id, row, probability in zip(
                request_ids, features, probabilities, strict=True
            )
        ]
        log = slot.serving_dir / "predictions" / f"{day}.jsonl"
        with log_lock:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as stream:
                stream.write("".join(lines))
        return identity["model_version"], probabilities

    @app.post("/predict", response_model=Prediction)
    def predict(
        customer: Customer,
        response: Response,
        x_request_id: str | None = Header(default=None),
        day: str = Depends(serving_date),
    ):
        version, probabilities = predict_and_log([customer], [x_request_id or None], day)
        response.headers["X-Model-Version"] = version
        return Prediction(probability_high_revenue=probabilities[0], model_version=version)

    @app.post("/predict/batch", response_model=BatchPrediction)
    def predict_batch(batch: Batch, response: Response, day: str = Depends(serving_date)):
        request_ids = [row.request_id for row in batch.rows]
        version, probabilities = predict_and_log(
            [row.customer for row in batch.rows], request_ids, day
        )
        response.headers["X-Model-Version"] = version
        predictions = [
            RowPrediction(request_id=request_id, probability_high_revenue=probability)
            for request_id, probability in zip(request_ids, probabilities, strict=True)
        ]
        return BatchPrediction(model_version=version, predictions=predictions)

    return app


app = create_app()
