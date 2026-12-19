"""Qualify each intent using complete reviewed case labels."""

from .replay import cli, integer, require, unique


def assess(cases, model, profile, limits):
    unique(row["id"] for row in cases)
    missing = []
    critical = []
    accepted = 0
    for row in cases:
        label = row["labels"].get(model)
        require(label is None or type(label) is bool,
                "invalid review label")
        if label is None:
            missing.append(row["id"])
        if row["critical"] and label is False:
            critical.append(row["id"])
        accepted += label is True
    n = len(cases)
    elapsed, cost = map(integer, profile)
    max_ms, max_mean = map(integer, limits)
    reason = "eligible"
    if not n or missing:
        reason = "incomplete"
    elif critical:
        reason = "critical"
    elif accepted * 100 < 95 * n:
        reason = "quality"
    elif elapsed > max_ms or cost > max_mean:
        reason = "service"
    return dict(reason=reason, accepted=accepted, assigned=n,
                reviewed=n-len(missing), missing=missing,
                critical_failed=critical, p95_ms=elapsed,
                spent_ud=cost*n, eligible=reason == "eligible")


def select(fixture, models, intent, limits=None):
    cases = [r for r in fixture["rows"] if r["intent"] == intent]
    records = {}
    eligible = []
    for model in sorted(models):
        profile = fixture["profiles"][model].get(intent)
        if profile is None:
            records[model] = dict(reason="unsupported")
            continue
        result = assess(cases, model, profile,
                        limits or fixture["limits"][intent])
        records[model] = result
        if result["eligible"]:
            eligible.append((result["spent_ud"],
                             result["p95_ms"], model))
    export = [m for _, _, m in sorted(eligible)]
    return dict(models=records, export=export,
                disposition="route" if export else "review")


def validate(fixture):
    ids = unique(r["id"] for r in fixture["rows"])
    expected = {f"{p}{i:02}" for p in "CXE"
                for i in range(1, 21)}
    require(ids == expected, "incomplete required case roster")
    intents = {"C": "catalog", "X": "carrier", "E": "job"}
    for row in fixture["rows"]:
        require(row["intent"] == intents[row["id"][0]],
                "unknown intent")
        require(type(row["critical"]) is bool and
                row["critical"] == (row["id"] == "X01"),
                "invalid critical label")
        require(set(row["labels"]) <= set(fixture["profiles"]),
                "dangling model reference")


def calculate(fixture, data):
    models = data["model_cases.json"]
    validate(models)
    intents = unique(fixture["rows"])
    require(intents == {"catalog", "carrier"}, "invalid intent")
    available = fixture["models"]
    unique(available)
    baseline = {k: select(models, ["frontier"], k)
                for k in fixture["rows"]}
    candidate = {}
    for k in fixture["rows"]:
        limits = models["limits"][k]
        if k == "carrier":
            limits = [fixture["carrier_limit_ms"], limits[1]]
        candidate[k] = select(models, available, k, limits)
    return dict(baseline=baseline, candidate=candidate,
                swift_only=select(models, ["swift"], "carrier"))


if __name__ == "__main__":
    raise SystemExit(cli(2, calculate))
