"""Link route metrics to overlapping and missing spans."""

from .provider import rates
from .replay import cli, integer, require, roster
from .reporting import p95


def decision(trace, stage, reason, now):
    trace["decisions"].append({
        **trace["labels"], "stage": stage,
        "reason": reason, "ms": now,
    })


def span(trace, sid, parent, start, end):
    trace["spans"][sid] = {
        **trace["labels"], "sid": sid, "parent": parent,
        "start": start, "end": end,
    }


def replay(row, wait_cap=None, missing_queue=("q43",)):
    rid, start, route, wait, elapsed, result = row
    prompt, policy = "p1", "policy-3"
    require(route in ("swift", "relay"), "unknown route")
    integer(start)
    integer(wait)
    integer(elapsed)
    require(result in ("answer", "hit", "local429",
                       "upstream429"), "invalid outcome")
    window = "before" if start < 5000 else "sale"
    trace = {
        "labels": {"rid": rid, "route": route,
                   "prompt": prompt, "policy": policy},
        "window": window, "decisions": [], "spans": {},
        "units": 0, "assigned_ms": start,
    }
    if window == "sale" and route == "relay":
        if wait_cap is not None:
            wait = min(wait, wait_cap)
    decision(trace, "admit", "accepted", start)
    if route == "swift":
        cache = "hit" if result == "hit" else "miss"
        decision(trace, "cache", cache, start)
    dispatch = start + wait
    end = dispatch
    if result == "hit":
        end += 200
        span(trace, "reuse", "request", start, end)
    elif result == "local429":
        decision(trace, "dispatch", "local429", dispatch)
    else:
        decision(trace, "dispatch", "started", dispatch)
        end += elapsed
        span(trace, "provider", "request", dispatch, end)
        if result == "upstream429":
            decision(trace, "provider", "upstream429", end)
        else:
            span(trace, "delivery", "request", end, end + 200)
            end += 200
            trace["units"] = 4 if route == "swift" else 12
        if route == "relay":
            span(trace, "queue", "request", start,
                 dispatch + 100)
            span(trace, "wait", "queue", start, dispatch)
    span(trace, "request", None, start, end)
    decision(trace, "terminal", result, end)
    if rid in missing_queue:
        del trace["spans"]["queue"]
    return trace


def trace_issue(trace):
    spans = trace["spans"]
    if "request" not in spans:
        return "missing:request"
    for sid, item in spans.items():
        start, end = item["start"], item["end"]
        if end < start:
            return f"bad-time:{sid}"
        if sid == "request":
            continue
        expected = "queue" if sid == "wait" else "request"
        parent = item["parent"]
        if parent not in spans:
            return f"missing-parent:{parent}"
        if parent != expected:
            return f"bad-parent:{sid}"
        outer = spans[parent]
        if start < outer["start"] or end > outer["end"]:
            return f"outside-parent:{sid}"
    result = trace["decisions"][-1]["reason"]
    route = trace["labels"]["route"]
    if result == "answer":
        expected = ["provider", "delivery"]
        if route == "relay":
            expected = ["queue", "wait", *expected]
    elif result == "hit":
        expected = ["reuse"]
    elif result == "upstream429":
        expected = ["provider"]
    else:
        expected = []
    for sid in expected:
        if sid not in spans:
            return f"missing:{sid}"
    return "complete"


def duration(item):
    return item["end"] - item["start"]


def summary(rows, rate):
    times = []
    misses = hits = lookups = local = upstream = units = 0
    complete_traces = 0
    for trace in rows:
        terminal = trace["decisions"][-1]
        ms = terminal["ms"] - trace["assigned_ms"]
        complete = terminal["reason"] in {"answer", "hit"}
        if complete:
            times.append(ms)
        misses += not complete or ms > 3000
        for event in trace["decisions"]:
            lookups += event["stage"] == "cache"
            hits += event["reason"] == "hit" and (
                event["stage"] == "cache"
            )
            local += event["reason"] == "local429" and (
                event["stage"] == "dispatch"
            )
            upstream += event["reason"] == "upstream429" and (
                event["stage"] == "provider"
            )
        units += trace["units"]
        complete_traces += trace_issue(trace) == "complete"
    return dict(done=len(times), assigned=len(rows),
                p95_ms=p95(times), misses=misses,
                cache=[hits, lookups], local429=local,
                upstream429=upstream, spent_ud=units*rate,
                complete_traces=complete_traces)


def arm(rows, rate, cap, missing):
    traces = [replay(row, cap, missing) for row in rows]
    result = summary(traces, rate)
    result["routes"] = {
        route: summary([t for t in traces
                        if t["labels"]["route"] == route], rate)
        for route in ("swift", "relay")
    }
    for trace in traces:
        trace["issue"] = trace_issue(trace)
    result["traces"] = traces
    return result


def calculate(fixture, data):
    roster(fixture["rows"], 6)
    rate = rates(data["rate_card.json"])["full"]
    rows = fixture["rows"]
    before = [row for row in rows if row[1] < 5000]
    sale = [row for row in rows if row[1] >= 5000]
    missing = fixture["missing_queue"]
    require(set(missing) <= {r[0] for r in rows}, "trace ref")
    baseline = arm(sale, rate, None, missing)
    candidate = arm(sale, rate, integer(fixture["wait_cap"]),
                    missing)
    path = next((t for t in baseline["traces"]
                 if t["labels"]["rid"] == "q42"), None)
    breakdown = None
    if path and trace_issue(path) == "complete":
        spans = path["spans"]
        breakdown = {k: duration(spans[k])
                     for k in ("wait", "provider", "delivery")}
        breakdown["total"] = duration(spans["request"])
    return dict(before=arm(before, rate, None, missing),
                baseline=baseline, candidate=candidate,
                q42_path_ms=breakdown)


if __name__ == "__main__":
    raise SystemExit(cli(8, calculate))
