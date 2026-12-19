"""Check exact response scope and independent prefix identity."""

from .provider import rates
from .replay import cli, integer, require, roster


FIELDS = ("tenant", "intent", "context", "prompt", "policy",
          "route")


def scope_for(tenant, intent, context, prompt, policy, route):
    return tenant, intent, context, prompt, policy, route


def lookup(scope, now, scores, entries, threshold):
    if scope[1] != "catalog":
        return "bypass", None
    best = None
    best_score = threshold
    reason = "empty"
    for entry in entries:
        if tuple(entry["scope"]) != tuple(scope):
            for field, old, new in zip(FIELDS, entry["scope"],
                                       scope):
                if old != new:
                    reason = f"scope:{field}"
                    break
            continue
        if now >= entry["expires"]:
            reason = "expired"
            continue
        score = scores.get(entry["id"], -1)
        if score < threshold:
            reason = "below_threshold"
            continue
        if best is None or score > best_score:
            best, best_score = entry, score
    if best is None:
        return reason, None
    return "response_hit", best["answer"]


def call(scope, warm, reuse, prefixes, rates_ud, minimum,
         account="sale"):
    identity = (account, scope[5], prefixes[scope[3]])
    eligible = account == "sale" and scope[5] == "swift"
    eligible = eligible and 3 >= minimum
    hit = reuse and eligible and identity in warm
    if eligible:
        warm.add(identity)
    rate = rates_ud["prefix"] if hit else rates_ud["full"]
    cost = 3 * rate + 2 * rates_ud["full"]
    return eligible, hit, cost


def run(fixture, card, reuse):
    prefixes = fixture["prefix"]
    rates_ud = rates(card)
    warm = {("sale", "swift", prefixes["p1"])}
    threshold = fixture["threshold"]
    require(type(threshold) in (int, float)
            and 0 <= threshold <= 1, "invalid threshold")
    entry = fixture["entry"]
    require(len(entry["scope"]) == 6, "invalid cache scope")
    integer(entry["expires"])
    lookups = served = reviewed = wrong = 0
    calls = eligible_calls = prefix_hits = spent = savings = 0
    trace = []
    for rid, now, scope, score, expected in fixture["rows"]:
        integer(now)
        require(len(scope) == 6 and type(score) in (int, float)
                and 0 <= score <= 1,
                "invalid cache candidate")
        reason, answer = "off", None
        if reuse:
            lookups += scope[1] == "catalog"
            scores = {entry["id"]: score}
            reason, answer = lookup(scope, now, scores, [entry],
                                    threshold)
        if answer is not None:
            served += 1
            reviewed += 1
            wrong += answer != expected
            trace.append(dict(rid=rid, reason=reason, calls=0,
                              ud=0, correct=answer == expected))
            continue
        eligible, hit, cost = call(
            scope, warm, reuse, prefixes, rates_ud,
            fixture["min_prefix"]
        )
        calls += 1
        eligible_calls += eligible
        prefix_hits += hit
        spent += cost
        savings += 5 * rates_ud["full"] - cost
        trace.append(dict(rid=rid, reason=reason, calls=1,
                          prefix_hit=hit, eligible=eligible,
                          ud=cost, rate=card["revision"]))
    return dict(calls=calls, spent_ud=spent, response=[served,
                lookups], wrong=[wrong, reviewed],
                prefix=[prefix_hits, eligible_calls],
                prefix_ud_saved=savings, decisions=trace)


def calculate(fixture, data):
    roster(fixture["rows"], 5)
    card = data["rate_card.json"]
    baseline = run(fixture, card, False)
    candidate = run(fixture, card, True)
    return dict(baseline=baseline, candidate=candidate,
                avoided=baseline["calls"]-candidate["calls"],
                ud_saved=(baseline["spent_ud"] -
                          candidate["spent_ud"]))


if __name__ == "__main__":
    raise SystemExit(cli(5, calculate))
