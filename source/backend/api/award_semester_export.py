"""JSON and lossless relational CSV exports for the synthetic semester."""

import csv
import json

from .award_semester import normalized_bytes

RELATIONS = ("people", "offerings", "enrollments", "assessments", "observations", "history", "standings")


def export(data, directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "semester.json").write_bytes(normalized_bytes(data))
    metadata = {key: value for key, value in data.items() if key not in RELATIONS}
    _write(directory, "manifest", [metadata])
    questions = []
    for name in RELATIONS:
        rows = data[name]
        if name == "observations":
            questions = [dict(observation=row["id"], **question)
                         for row in rows for question in row["questions"]]
            rows = [{key: value for key, value in row.items() if key != "questions"} for row in rows]
        _write(directory, name, rows)
    _write(directory, "questions", questions)


def _write(directory, name, rows):
    with (directory / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: json.dumps(value, ensure_ascii=False, sort_keys=True)
                          for key, value in row.items()} for row in rows)


def read_csv(directory):
    def read(name):
        with (directory / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
            return [{key: json.loads(value) for key, value in row.items()} for row in csv.DictReader(stream)]
    data, = read("manifest")
    data.update({name: read(name) for name in RELATIONS})
    by_id = {row["id"]: row for row in data["observations"]}
    for row in by_id.values():
        row["questions"] = []
    for question in read("questions"):
        by_id[question.pop("observation")]["questions"].append(question)
    return data
