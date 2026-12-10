"""Lab 11 served predictions: TODO 1 join_labels, TODO 2 window_model, supplied commands.

Run one TODO at a time, then everything:

    uv run --locked pytest tests/unit/test_served.py -q -k join      # needs only TODO 1
    uv run --locked pytest tests/unit/test_served.py -q -k window    # needs only TODO 2
    uv run --locked pytest tests/unit/test_served.py -q

Tests of the score command need both TODOs; the other tests pass from the start.
"""

import json
import re
from pathlib import Path

import pandas as pd
import pytest

from highrev.monitoring import FEATURES, KEY, TARGET, served
from highrev.monitoring.replay import read_day
from highrev.monitoring.served import join_labels, window_model
from highrev.monitoring.simulate import generate
from highrev.monitoring.validate import validate_stream

ROOT = Path(__file__).resolve().parents[2]
DAY1, DAY2, DAY3 = "2026-10-01", "2026-10-02", "2026-10-03"
LABELS, OUT = Path("data/05_serving/lab09/none"), Path("data/05_serving/served/none")
REPORTS = Path("data/08_reporting/monitoring/served/none")
PROBABILITY = "probability_high_revenue"
CUSTOMER = dict(
    zip(FEATURES, [8.0, 31.126027397260277, "F", True, "Poland", None, "Linux"], strict=True)
)


def record(request_id, probability=0.25, version="lab07-v1", ts="2026-12-09T10:00:00+00:00"):
    """One line of the prediction log, as lab07.live_api writes it."""
    request = {"ts": ts, "request_id": request_id}
    model = {"model_version": version, "registry_version": "1"}
    return {**request, **model, **CUSTOMER, PROBABILITY: probability}


def log_frame(*records):
    """The frame that the supplied readers give to both TODOs."""
    columns = ["request_id", "ts", "model_version", PROBABILITY]
    return pd.DataFrame(list(records), columns=columns).astype(dict.fromkeys(columns[:3], "str"))


def reality_frame(labels):
    frame = pd.DataFrame({"date": DAY1, KEY: list(labels), TARGET: list(labels.values())})
    return frame.astype({"date": "str", KEY: "str", TARGET: "int64"})


# --- TODO 1: join_labels ---------------------------------------------------------------


def check_counts(counts, log, reality, **expected):
    assert counts == expected
    assert all(type(value) is int for value in counts.values()), "counts must be plain ints"
    assert counts["logged"] == len(log)
    assert counts["logged"] == sum(
        counts[name] for name in ("matched", "null_request_id", "unlabelled")
    )
    assert len(reality) == counts["matched"] + counts["unmatched"]


def test_join_pairs_each_prediction_with_its_own_label():
    log = log_frame(record("a", 0.9), record("b", 0.2), record("c", 0.4))
    reality = reality_frame({"c": 0, "a": 1, "b": 0})  # another order than the log
    joined, counts = join_labels(log, reality)
    pairs = joined.set_index("request_id")[[PROBABILITY, TARGET]]
    assert pairs.loc["a"].tolist() == [0.9, 1]
    assert pairs.loc["b"].tolist() == [0.2, 0]
    assert pairs.loc["c"].tolist() == [0.4, 0]
    check_counts(
        counts, log, reality, logged=3, matched=3, null_request_id=0, unlabelled=0, unmatched=0
    )


def test_join_counts_what_has_no_partner_and_leaves_it_out():
    log = log_frame(
        *[record(name, 0.9) for name in ("a", "b", "c", "d")],
        *[record(None, 0.6)] * 2,
        *[record(f"manual-{n}", 0.7) for n in range(3)],
    )
    reality = reality_frame({"a": 1, "b": 0, "c": 1, "d": 1, "lost-1": 1})
    joined, counts = join_labels(log, reality)
    assert sorted(joined["request_id"]) == ["a", "b", "c", "d"]
    assert joined[TARGET].sum() == 3 and (joined[PROBABILITY] == 0.9).all()
    assert pd.api.types.is_integer_dtype(joined[TARGET]), "high_revenue must stay an int"
    check_counts(
        counts, log, reality, logged=9, matched=4, null_request_id=2, unlabelled=3, unmatched=1
    )


def test_join_never_matches_a_missing_request_id():
    log = log_frame(record(None), record("a"))
    reality = reality_frame({"a": 1, "nan": 1, "None": 1, "": 1, None: 1})
    joined, counts = join_labels(log, reality)
    assert joined["request_id"].tolist() == ["a"]
    check_counts(
        counts, log, reality, logged=2, matched=1, null_request_id=1, unlabelled=0, unmatched=4
    )


@pytest.mark.parametrize(
    ("log", "reality", "matched"),
    [
        pytest.param(log_frame(record("x"), record(None)), reality_frame({}), 0, id="no labels"),
        pytest.param(log_frame(record(None)), reality_frame({"a": 1}), 0, id="only null ids"),
        pytest.param(log_frame(), reality_frame({"a": 1}), 0, id="empty log"),
    ],
)
def test_join_without_any_match_is_empty_not_an_error(log, reality, matched):
    joined, counts = join_labels(log, reality)
    assert len(joined) == matched and {PROBABILITY, TARGET} <= set(joined.columns)
    nulls = int(log["request_id"].isna().sum())
    check_counts(
        counts,
        log,
        reality,
        logged=len(log),
        matched=matched,
        null_request_id=nulls,
        unlabelled=len(log) - nulls,
        unmatched=len(reality),
    )


@pytest.mark.parametrize("where", ["log", "reality"])
def test_join_refuses_duplicated_ids_and_says_how_many(where):
    log = log_frame(*[record(name) for name in ("a", "b", "c", "d", "e")])
    reality = reality_frame(dict.fromkeys("abcde", 1))
    if where == "log":  # three rows repeat an earlier id, with the same or another answer
        log = pd.concat([log, log_frame(record("a"), record("b", 0.8), record("b"))])
    else:
        reality = pd.concat([reality, reality_frame({"a": 1, "b": 0, "c": 1})])
    with pytest.raises(ValueError, match=r"\b3\b"):
        join_labels(log.reset_index(drop=True), reality.reset_index(drop=True))


def test_join_refuses_duplicates_that_have_no_partner():
    with pytest.raises(ValueError, match=r"\b1\b"):
        join_labels(log_frame(record("x"), record("x"), record("a")), reality_frame({"a": 1}))


def test_join_does_not_change_its_inputs():
    log, reality = log_frame(record("a"), record(None), record("x")), reality_frame({"a": 1})
    before = log.copy(deep=True), reality.copy(deep=True)
    join_labels(log, reality)
    pd.testing.assert_frame_equal(log, before[0])
    pd.testing.assert_frame_equal(reality, before[1])


# --- TODO 2: window_model --------------------------------------------------------------


def test_window_with_one_model_returns_its_version():
    version = window_model(
        log_frame(record("a", version="lab07-v2"), record(None, version="lab07-v2"))
    )
    assert version == "lab07-v2" and isinstance(version, str)


def test_window_with_several_models_is_refused_with_the_evidence():
    times = [f"2026-12-09T10:00:{second}+00:00" for second in range(10, 22)]
    first = [record(f"a{n}", version="lab07-v1", ts=times[n]) for n in range(7)]
    second = [record(f"b{n}", version="lab07-v2", ts=times[n + 7]) for n in range(5)]
    with pytest.raises(ValueError) as refused:
        window_model(log_frame(*first, *second))
    message = str(refused.value)
    assert "lab07-v1" in message and "lab07-v2" in message
    assert re.search(r"\b7\b", message) and re.search(r"\b5\b", message), "rows per version"
    for ts in (times[0], times[6], times[7], times[11]):
        assert ts in message, "first and last ts of each version"


def test_window_with_one_row_of_another_model_is_refused():
    rows = [record(f"a{n}", version="lab07-v2") for n in range(99)]
    with pytest.raises(ValueError, match="lab07-v1"):
        window_model(log_frame(*rows, record(None, version="lab07-v1")))


def test_window_without_rows_is_refused():
    with pytest.raises(ValueError):
        window_model(log_frame())


# --- a small project for the commands --------------------------------------------------


@pytest.fixture
def project(tmp_path, monkeypatch):
    """An empty project root and serving folder; the tests add days to it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SERVING_DIR", str(tmp_path / "serving"))
    for version in ("lab07-v1", "lab07-v2"):
        folder = tmp_path / "serving" / "models" / version
        folder.mkdir(parents=True)
        metadata = {"model_version": version, "protocol_id": f"protocol of {version}"}
        (folder / "lab07-model.json").write_text(json.dumps(metadata), encoding="utf-8")
    return tmp_path


def add_day(date, records=None, labels=None):
    """One date of the labels stream and, if records are given, its prediction log."""
    folder = LABELS / date
    folder.mkdir(parents=True)
    (folder / "serving.csv").write_text("date,row_id\n", encoding="utf-8")  # never read here
    if labels is not None:
        lines = [f"{date},{row_id},{label}\n" for row_id, label in labels.items()]
        text = "".join(["date,row_id,high_revenue\n", *lines])
        (folder / "reality.csv").write_text(text, encoding="utf-8", newline="\n")
    if records is not None:
        write_log(date, "".join(json.dumps(row) + "\n" for row in records))


def write_log(date, text):
    logs = Path("serving/predictions")
    logs.mkdir(exist_ok=True)
    (logs / f"{date}.jsonl").write_text(text, encoding="utf-8")


@pytest.fixture
def run(project, capsys):
    """Run a command; return (exit code, stdout, stderr). An unfinished TODO fails the test."""

    def command(name, **options):
        defaults = {
            "join": {"labels": LABELS},
            "collect": {"labels": LABELS, "out": OUT},
            "score": {"stream": OUT},
        }
        arguments = [name]
        for option, value in {**defaults[name], **options}.items():
            arguments += [f"--{option}", str(value)]
        code = served.main(arguments)
        output = capsys.readouterr()
        if "TODO" in output.err:
            pytest.fail(output.err.strip())
        return code, output.out, output.err

    return command


def verdicts(**problems):
    """The schema.json files that validate would write for the collected stream."""
    for folder in OUT.glob("*-*-*"):
        found = problems.get(folder.name.replace("-", "_"), [])
        (REPORTS / folder.name).mkdir(parents=True)
        text = json.dumps({"date": folder.name, "ok": not found, "problems": found})
        (REPORTS / folder.name / "schema.json").write_text(text, encoding="utf-8")


def files_under(folder):
    return sorted(path for path in Path(folder).rglob("*") if path.is_file())


# --- join command ----------------------------------------------------------------------


def test_join_command_prints_counts_and_writes_nothing(project, run):
    add_day(DAY1, [record("a"), record(None), record("manual-1")], {"a": 1, "b": 0})
    add_day(DAY2, None, {"a": 1})
    add_day(DAY3, [record("a")])  # its labels have not arrived
    before = files_under(project)
    code, out, _ = run("join")
    assert code == 0 and files_under(project) == before
    first, second, third = out.splitlines()
    assert first == (f"{DAY1}: logged 3, matched 1, null_request_id 1, unlabelled 1, unmatched 1")
    assert second.startswith(f"{DAY2}: no log")
    assert third == f"{DAY3}: logged 1, matched 0, null_request_id 0, unlabelled 1, unmatched 0"


def test_join_command_names_the_date_of_a_duplicate(run):
    add_day(DAY1, [record("a")], {"a": 1})
    add_day(DAY2, [record("a"), record("a")], {"a": 1})
    code, out, error = run("join")
    assert code == 1 and out.startswith(f"{DAY1}: logged 1")
    assert error.startswith(f"error: {DAY2}: ")


# --- collect command (supplied) --------------------------------------------------------


def test_collect_writes_every_logged_row(run):
    add_day(DAY1, [record("a", 0.1), record(None, 0.2), record("manual-1", 0.3)], {"a": 1})
    add_day(DAY2, None, {"a": 1})
    add_day(DAY3, [record("a")])
    code, _, _ = run("collect")
    assert code == 0
    assert [path.relative_to(OUT).as_posix() for path in files_under(OUT)] == [
        f"{DAY1}/predictions.csv",
        f"{DAY1}/reality.csv",
        f"{DAY1}/serving.csv",
        f"{DAY3}/predictions.csv",
        f"{DAY3}/serving.csv",
        "collect.json",
    ]
    features = "8.0,31.126027397260277,F,True,Poland,,Linux"
    assert (OUT / DAY1 / "serving.csv").read_bytes().decode() == (
        f"date,row_id,{','.join(FEATURES)}\n"
        f"{DAY1},a,{features}\n{DAY1},,{features}\n{DAY1},manual-1,{features}\n"
    )
    served_by = "2026-12-09T10:00:00+00:00,lab07-v1"
    assert (OUT / DAY1 / "predictions.csv").read_bytes().decode() == (
        f"date,request_id,ts,model_version,{PROBABILITY}\n"
        f"{DAY1},a,{served_by},0.1\n{DAY1},,{served_by},0.2\n{DAY1},manual-1,{served_by},0.3\n"
    )
    assert (OUT / DAY1 / "reality.csv").read_bytes() == (LABELS / DAY1 / "reality.csv").read_bytes()
    assert json.loads((OUT / "collect.json").read_text(encoding="utf-8")) == {
        "rows": {DAY1: 3, DAY3: 1},
        "labels_without_traffic": [DAY2],
    }


def test_ids_and_probabilities_survive_unchanged(run):
    ids = ["NA", "007", "nan", "None", "1e5", " padded ", 'a,"b"', "żółw", None]
    probabilities = [0.47999998927116394, 0.1 + 0.2, 1 / 3, 5e-324, 0.0, 1.0, 2 / 3, 0.7, 0.9]
    add_day(DAY1, [record(*pair) for pair in zip(ids, probabilities, strict=True)])
    assert run("collect")[0] == 0
    raw = served.read_log(Path("serving/predictions") / f"{DAY1}.jsonl")
    for log in (raw, served.read_predictions(OUT / DAY1 / "predictions.csv")):
        assert log["request_id"].isna().tolist() == [False] * 8 + [True]
        assert log["request_id"].tolist()[:8] == ids[:8]
        assert log[PROBABILITY].tolist() == probabilities


def test_collected_stream_equals_the_replayed_one_and_validates(run):
    pool = pd.DataFrame({KEY: [f"customers:x:{n}" for n in range(60)]})
    pool["pages_visited"] = [n / 7 for n in range(60)]
    pool["age_first_order"] = [20 + n / 3 for n in range(60)]
    for column in FEATURES[2:]:
        pool[column] = [f"{column}-{n % 3}" for n in range(60)]
    pool["gender"] = ["F", "M", None] * 20
    pool["campaign"] = [True, False] * 30
    pool[TARGET] = [n % 4 == 0 for n in range(60)]
    settings = {"days": 2, "start_day": 1, "batch_rows": 40, "seed": 7}
    generate(pool, LABELS.parent, "none", **settings)
    for date in (DAY1, DAY2):
        rows = [{**record(row["request_id"]), **row["customer"]} for row in read_day(LABELS, date)]
        write_log(date, "".join(json.dumps(row) + "\n" for row in rows))
    assert run("collect")[0] == 0
    for date in (DAY1, DAY2):
        for name in ("serving.csv", "reality.csv"):
            assert (OUT / date / name).read_bytes() == (LABELS / date / name).read_bytes()
    summaries = validate_stream(pool, OUT, REPORTS, dict.fromkeys(FEATURES, 0.1))
    assert [summary["problems"] for summary in summaries] == [[], []]


def test_collect_refuses_an_existing_or_outside_folder(project, run):
    add_day(DAY1, [record("a")], {"a": 1})
    assert run("collect")[0] == 0
    before = {path: path.read_bytes() for path in files_under(project)}
    code, _, error = run("collect")
    assert code == 1 and "already exists" in error
    code, _, error = run("collect", out="elsewhere/none")
    assert code == 1 and "outside data/05_serving" in error
    assert {path: path.read_bytes() for path in files_under(project)} == before


def test_collect_without_any_log_is_an_error(run):
    add_day(DAY1, None, {"a": 1})
    code, _, error = run("collect")
    assert code == 1 and "replay" in error
    assert not OUT.parent.exists()


BAD_LINES = {
    "half a line": '{"ts": "2026-12-',
    "blank line": "",
    "not a record": "[1, 2]",
    "missing key": json.dumps({"request_id": "b"}),
    "numeric id": json.dumps(record(7)),
    "empty id": json.dumps(record("")),
    "no probability": json.dumps(record("b", None)),
    "NaN probability": json.dumps(record("b", float("nan"))),
    "no model version": json.dumps(record("b", version=None)),
}


@pytest.mark.parametrize("line", BAD_LINES.values(), ids=BAD_LINES.keys())
def test_a_malformed_log_line_is_named(run, line):
    add_day(DAY1, None, {"a": 1})
    write_log(DAY1, f"{json.dumps(record('a'))}\n{line}\n{json.dumps(record('c'))}\n")
    code, _, error = run("collect")
    assert code == 1 and f"{DAY1}.jsonl, line 2" in error
    assert not OUT.parent.exists()


def test_an_empty_log_file_is_refused(run):
    add_day(DAY1, [], {"a": 1})
    code, _, error = run("collect")
    assert code == 1 and f"{DAY1}.jsonl has no rows" in error


@pytest.mark.parametrize(
    "row",
    [f"{DAY1},,1", f"{DAY2},b,1", f"{DAY1},b,2", f"{DAY1},b,", f"{DAY1},b,0.5", f"{DAY1},b"],
    ids=["no row_id", "another date", "label 2", "no label", "label 0.5", "short row"],
)
def test_bad_labels_are_refused(run, row):
    add_day(DAY1, [record("a")], {"NA": 1})
    with (LABELS / DAY1 / "reality.csv").open("a", encoding="utf-8") as file:
        file.write(row + "\n")
    code, _, error = run("collect")
    assert code == 1 and "reality.csv, row 2" in error
    assert not OUT.parent.exists()


def test_labels_without_a_column_are_refused(run):
    add_day(DAY1, [record("a")])
    (LABELS / DAY1 / "reality.csv").write_text(f"date,id\n{DAY1},a\n", encoding="utf-8")
    code, _, error = run("collect")
    assert code == 1 and "reality.csv" in error and "row_id" in error


@pytest.mark.parametrize("value", [None, "", "absent"])
def test_without_a_serving_folder_the_commands_stop(run, monkeypatch, value):
    add_day(DAY1, [record("a")], {"a": 1})
    if value is None:
        monkeypatch.delenv("SERVING_DIR")
    else:
        monkeypatch.setenv("SERVING_DIR", value)
    for command in ("join", "collect", "score"):
        code, _, error = run(command)
        assert code == 1 and "SERVING_DIR" in error


def test_an_unfinished_todo_is_an_error_without_a_traceback(project, monkeypatch, capsys):
    def unfinished(log, reality):
        raise NotImplementedError("TODO 1: join_labels")

    monkeypatch.setattr(served, "join_labels", unfinished)
    add_day(DAY1, [record("a")], {"a": 1})
    assert served.main(["join", "--labels", str(LABELS)]) == 1
    assert capsys.readouterr().err == "error: TODO 1: join_labels\n"


# --- score command (needs both TODOs, except for its first checks) ---------------------


def test_columns_equal_those_of_score_batches():
    text = (ROOT / "lab07" / "lab07" / "score_batches.py").read_text(encoding="utf-8")
    names = {}
    exec("\n".join(re.findall(r"^(?:METRICS|IDENTITY|COLUMNS) = .+$", text, re.MULTILINE)), names)
    assert served.COLUMNS == [
        *names["COLUMNS"],
        "logged",
        "null_request_id",
        "unlabelled",
        "unmatched",
    ]


def test_score_asks_for_collect_and_validate_first(run):
    add_day(DAY1, [record("a")], {"a": 1})
    assert "run collect first" in run("score")[2]
    run("collect")
    code, _, error = run("score")
    assert code == 1 and "run validate first" in error
    verdicts()
    (OUT / DAY1 / "predictions.csv").rename("predictions.csv")  # as in a simulated stream
    code, _, error = run("score")
    assert code == 1 and "predictions.csv" in error and "collect" in error
    assert not (REPORTS / "scores.csv").exists()


def scores():
    return pd.read_csv(REPORTS / "scores.csv", dtype=str, keep_default_na=False)


def test_score_uses_the_logged_probabilities_of_matched_rows(run):
    matched = {"a": (0.9, 1), "b": (0.5, 0), "c": (0.2, 1), "d": (0.1, 0)}
    records = [record(name, probability) for name, (probability, _) in matched.items()]
    records += [record(None, 1.0), record("manual-1", 1.0), record("manual-2", 1.0)]
    add_day(DAY1, records, {**{name: label for name, (_, label) in matched.items()}, "lost": 1})
    Path("data/01_raw.dvc").write_text("outs:\n- md5: abc.dir\n  size: 1\n", encoding="utf-8")
    run("collect")
    verdicts()
    code, out, _ = run("score")
    assert code == 0 and "scores.csv" in out
    table = scores()
    assert list(table.columns) == served.COLUMNS
    row = table.iloc[0].to_dict()
    assert (row["date"], row["status"], row["n"]) == (DAY1, "scored", "4")
    assert float(row["roc_auc"]) == 0.75  # 3 of the 4 (positive, negative) pairs in order
    assert float(row["accuracy"]) == 0.5  # 0.5 counts as a predicted 1
    assert float(row["mean_probability"]) == pytest.approx(0.425)
    assert float(row["positive_rate"]) == 0.5
    assert row["model_version"] == "lab07-v1" and row["protocol_id"] == "protocol of lab07-v1"
    assert row["git_commit"] == "unknown" and row["data_hash"] == "abc.dir"  # no Git repository
    counts = [row[name] for name in ("logged", "null_request_id", "unlabelled", "unmatched")]
    assert counts == ["7", "1", "2", "1"]
    assert not list(REPORTS.glob("*.tmp"))


def test_score_skips_a_date_with_empty_metrics_never_zero(run):
    both = [record("a", 0.9), record("b", 0.1)]
    other_model = [record("a", 0.9, "lab07-v2"), record("b", 0.1, "lab07-v2")]
    add_day("2026-10-01", both, {"a": 1, "b": 0})
    add_day("2026-10-02", both, {"a": 1, "b": 0})
    add_day("2026-10-03", both)  # no reality.csv
    add_day("2026-10-04", both, {"x": 1})
    add_day("2026-10-05", both, {"a": 0, "b": 0})
    add_day("2026-10-06", other_model, {"a": 1, "b": 0})
    run("collect")
    verdicts(**{"2026_10_02": ["missing column: browser"]})
    assert run("score")[0] == 0
    table = scores()
    assert table["status"].tolist() == [
        "scored",
        "skipped: schema",
        "skipped: no labels",
        "skipped: no labels",
        "skipped: one class",
        "scored",
    ]
    skipped = table[table["status"] != "scored"]
    assert (skipped[["n", "roc_auc", "accuracy", "mean_probability", "positive_rate"]] == "").all(
        axis=None
    )
    assert table["model_version"].tolist() == ["lab07-v1"] * 5 + ["lab07-v2"]
    assert table["protocol_id"].iloc[5] == "protocol of lab07-v2"
    assert table["logged"].tolist() == ["2"] * 6
    assert table["unlabelled"].tolist() == ["0", "0", "2", "2", "0", "0"]


def test_score_skips_a_date_without_a_schema_verdict(run):
    for date in (DAY1, DAY2):
        add_day(date, [record("a"), record("b")], {"a": 1, "b": 1})
    run("collect")
    verdicts()
    (REPORTS / DAY2 / "schema.json").unlink()
    assert run("score")[0] == 0
    assert scores()["status"].tolist() == ["skipped: one class", "skipped: schema"]


@pytest.mark.parametrize(
    "second_day",
    [
        pytest.param([record("a"), record("b", version="lab07-v2")], id="two models"),
        pytest.param([record("a"), record("a")], id="duplicated id"),
    ],
)
@pytest.mark.parametrize("problems", [[], ["missing column: browser"]], ids=["ok", "schema break"])
def test_score_writes_nothing_when_one_date_is_refused(run, second_day, problems):
    add_day(DAY1, [record("a", 0.9), record("b", 0.1)], {"a": 1, "b": 0})
    add_day(DAY2, second_day, {"a": 1, "b": 0})
    run("collect")
    verdicts(**{DAY2.replace("-", "_"): problems})
    code, _, error = run("score")
    assert code == 1 and error.startswith(f"error: {DAY2}: ")
    assert [path.name for path in files_under(REPORTS)] == ["schema.json"] * 2


def test_score_needs_the_metadata_of_the_served_model(run):
    add_day(DAY1, [record("a", version="lab07-v9")], {"a": 1})
    run("collect")
    verdicts()
    code, _, error = run("score")
    assert code == 1 and "lab07-v9" in error and "lab07-model.json" in error
    assert not (REPORTS / "scores.csv").exists()
