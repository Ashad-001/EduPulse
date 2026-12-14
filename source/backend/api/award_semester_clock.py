"""Source availability rules for the fictional semester, before canonical import."""


def available_observations(data, checkpoint):
    cutoff = data["checkpoints"][checkpoint]
    enrollments = {row["id"]: row for row in data["enrollments"]}
    rows = []
    for item in data["observations"]:
        if item["available_at"] > cutoff or enrollments[item["enrollment"]]["enrolled_at"] > cutoff:
            continue
        row = item.copy()
        if row["released_at"] and row["released_at"] > cutoff:
            row["released_at"] = None
        rows.append(row)
    return rows
