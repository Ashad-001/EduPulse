"""Read the fixed offline benchmark, returning aggregate allowlisted fields only."""
import json
import math
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPORT_PATH = BACKEND / "ml/experiments/results/uci_math_model_comparison_seed42.json"
MANIFEST_PATH = BACKEND / "ml/datasets/raw/uci_student_performance/dataset-manifest.json"
METHODS = (
    ("training_target_median", "Training median", "baseline"),
    ("g1_carry_forward", "G1 carry-forward", "baseline"),
    ("linear_regression", "Linear Regression", "learned"),
    ("ridge", "Ridge Regression", "learned"),
    ("random_forest", "Random Forest", "learned"),
)


def require(condition):
    if not condition:
        raise ValueError("Invalid aggregate benchmark")


def number(value, minimum=None, maximum=None):
    require(type(value) in (int, float) and math.isfinite(value))
    require(minimum is None or value >= minimum)
    require(maximum is None or value <= maximum)
    return value


def text(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 2000)
    return value


def read_json(path):
    require(path.stat().st_size <= 1_000_000)
    def reject_constant(value):
        raise ValueError("Non-finite JSON number")
    result = json.loads(path.read_text(encoding="utf8"), parse_constant=reject_constant)
    require(isinstance(result, dict))
    return result


def load_benchmark():
    report, manifest = read_json(REPORT_PATH), read_json(MANIFEST_PATH)
    require(type(report["report_schema_version"]) is int and report["report_schema_version"] == 1)
    dataset, contract, split = report["dataset"], report["contract"], report["split"]
    cv, test = report["cross_validation"], report["held_out_test"]
    require(dataset["doi"] == manifest["doi"] == "10.24432/C5TG7T")
    require(dataset["csv_sha256"] == manifest["extraction"]["sha256"])
    require(re.fullmatch(r"[a-f0-9]{64}", dataset["csv_sha256"]) is not None)
    require(dataset["rows"] == manifest["inspection"]["rows"] == 395)
    require(dataset["columns"] == manifest["inspection"]["column_count"] == 33)
    require(type(dataset["rows"]) is int and type(dataset["columns"]) is int)
    text(dataset["name"])
    require(contract["features"] == ["G1"] and contract["target"] == "G3" and contract["native_scale"] == [0, 20])
    require(all(type(value) is int for value in contract["native_scale"]))
    require(manifest["research_contract"]["primary_features"] == ["G1"] and manifest["research_contract"]["target"] == "G3")
    require(split["seed"] == 42 and split["train_count"] == 316 and split["test_count"] == test["observations"] == 79)
    require(split["train_count"] + split["test_count"] == dataset["rows"])
    require(all(type(split[key]) is int for key in ("seed", "train_count", "test_count")))
    require(cv["fold_count"] == 5 and cv["random_state"] == 42 and cv["shuffle"] is True)
    require(report["validation"]["status"] == "passed")
    require(report["selection"]["test_metrics_used_for_selection"] is False)
    ids = {key for key, label, kind in METHODS}
    require(set(cv["results"]) == set(test["results"]) == ids)
    methods = []
    for key, label, kind in METHODS:
        summary, held = {}, {}
        for metric in ("mae", "rmse", "r2"):
            item = cv["results"][key]["summary"][metric]
            require(item["status"] == "valid" and item["valid_folds"] == cv["fold_count"])
            summary[metric] = {
                "mean": number(item["mean"], 0 if metric != "r2" else None, 1 if metric == "r2" else None),
                "std": number(item["std"], 0),
            }
            held[metric] = number(test["results"][key][metric], 0 if metric != "r2" else None, 1 if metric == "r2" else None)
        require(test["results"][key]["r2_status"] == "valid")
        methods.append({"id": key, "label": label, "kind": kind, "cv": summary, "test": held})
    learned = [row for row in methods if row["kind"] == "learned"]
    selected = min(learned, key=lambda row: row["cv"]["mae"]["mean"])["id"]
    require(report["selection"]["selected_learned_model"] == selected)
    beats = min(row["cv"]["mae"]["mean"] for row in learned) < next(row for row in methods if row["id"] == "g1_carry_forward")["cv"]["mae"]["mean"]
    require(report["selection"]["selected_learned_beats_carry_forward_cv"] is beats)
    require(manifest["official_url"] == "https://archive.ics.uci.edu/dataset/320/student-performance")
    require(manifest["license"] == "CC BY 4.0" and manifest["license_url"] == "https://creativecommons.org/licenses/by/4.0/")
    return {
        "schema_version": 1,
        "dataset": {key: dataset[key] for key in ("name", "doi", "csv_sha256", "rows", "columns")},
        "contract": {key: contract[key] for key in ("features", "target", "native_scale")},
        "split": {key: split[key] for key in ("seed", "train_count", "test_count")},
        "cross_validation": {"fold_count": cv["fold_count"], "scope": text(cv["scope"]), "aggregation": text(cv["aggregation"])},
        "selection": {"selected_learned_model": selected, "criterion": text(report["selection"]["criterion"]), "test_metrics_used_for_selection": False},
        "methods": methods,
        "provenance": {"subject": text(manifest["subject"]), "creator": text(manifest["creator"]), "citation": text(manifest["dataset_citation"]), "official_url": manifest["official_url"], "doi_url": "https://doi.org/" + dataset["doi"], "license": manifest["license"], "license_url": manifest["license_url"]},
        "limitations": text(report["limitations"]),
    }
