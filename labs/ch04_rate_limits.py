"""Replay rolling account and tenant allowance windows."""

from heapq import heappop, heappush
from itertools import count

from .provider import ready_at, rates, quote_check, scripted
from .replay import cli, integer, require, roster


def run(fixture, card, paced):
    WINDOWS = fixture["windows"]
    ROUTES = fixture["routes"]
    ROSTER = fixture["rows"]
    ids = roster(ROSTER, 4)
    SCRIPT = scripted(fixture["script"], ids, 2)
    RATE = rates(card)["full"]
    DELIVERY = card["delivery_ms"]
    ATTEMPTS = card["attempt_limit"]
    trace, attempts = [], {}

    def emit(*fields):
        trace.append(list(fields))

    for window, starts, units in WINDOWS.values():
        require(integer(window) > 0, "invalid window")
        integer(starts)
        integer(units)
    for row in ROSTER:
        require(row[1] in WINDOWS, "dangling tenant")
        integer(row[2])
        require(row[3] and set(row[3]) <= set(ROUTES),
                "invalid proposal order")
        for n in range(1, min(ATTEMPTS, len(row[3])) + 1):
            require((row[0], n) in SCRIPT, "missing attempt")
    orders = {row[0]: row[3] for row in ROSTER}
    for rid, number in SCRIPT:
        require(1 <= integer(number) <= len(orders[rid]),
                "dangling attempt number")
    history = {scope: [] for scope in WINDOWS}
    events = []
    serial = count()
    requests = {}
    totals = dict(calls=0, upstream_429=0, waits=0, spent_ud=0,
                  answers=0)

    def schedule(now, rid, event, result=None):
        heappush(events, (now, next(serial), rid, event, result))

    for rid, tenant, arrival, order in ROSTER:
        requests[rid] = dict(
            tenant=tenant, order=order,
            deadline=arrival + card["live_deadline_ms"],
            calls=0, spent=0, hold=0, cap=fixture["cap_ud"],
        )
        schedule(arrival, rid, "propose")

    while events:
        now, _, rid, event, result = heappop(events)
        row = requests[rid]
        calls = row["calls"]
        if event == "deliver":
            totals["answers"] += 1
            emit(now, rid, "answer")
            continue
        if event == "result":
            status, charge, hint = result
            row["hold"] = 0
            row["spent"] += charge
            totals["spent_ud"] += charge
            emit(now, rid, calls, status, f"charge_ud={charge}")
            if status == "ok":
                schedule(now + DELIVERY, rid, "deliver")
                continue
            totals["upstream_429"] += 1
            if hint and calls < min(ATTEMPTS, len(row["order"])):
                route = row["order"][calls]
                latest = (row["deadline"] - ROUTES[route][0]
                          - DELIVERY)
                if now + hint > latest:
                    emit(now, rid, "review:deadline")
                else:
                    schedule(now + hint, rid, "propose")
            elif calls >= min(ATTEMPTS, len(row["order"])):
                emit(now, rid, "review:attempts")
            else:
                emit(now, rid, "review:no_hint")
            continue

        model = row["order"][calls]
        limit, units, quote = ROUTES[model]
        latest = row["deadline"] - DELIVERY - limit
        if now > latest:
            emit(now, rid, "review:deadline")
            continue
        if row["spent"] + row["hold"] + quote > row["cap"]:
            emit(now, rid, "review:spend")
            continue

        scopes = ("sale", row["tenant"])
        ready = ready_at(history, scopes, now, units, WINDOWS)
        if paced and ready != now:
            if ready is None or ready > latest:
                emit(now, rid, "review:capacity")
            else:
                totals["waits"] += 1
                emit(now, rid, "wait:capacity", f"until={ready}")
                schedule(ready, rid, "propose")
            continue

        row["hold"] = quote
        row["calls"] += 1
        totals["calls"] += 1
        emit(now, rid, row["calls"], model, f"hold_ud={quote}")
        if ready == now:
            for scope in scopes:
                history[scope].append((now, units))
            result = SCRIPT[rid, row["calls"]]
        else:
            result = ("429:quota", 100, 0, 400)
        status, elapsed, billed, hint = result
        require(status in ("ok", "429:hint", "429:quota"),
                "invalid provider outcome")
        charge = billed * RATE
        quote_check(elapsed, charge, limit, quote)
        integer(hint)
        aid = f"{rid}:{row['calls']}"
        attempts[aid] = dict(rid=rid, route=model, start=now,
                             end=now+elapsed, outcome=status,
                             allowed_units=units, billed=billed,
                             ud=charge, reserved_ud=quote,
                             rate=card["revision"])
        schedule(now + elapsed, rid, "result",
                 (status, charge, hint))

    dispositions = {}
    for event in trace:
        if event[2] == "answer" or str(event[2]).startswith(
                "review:"):
            dispositions[event[1]] = event[2]
    require(set(dispositions) == ids, "missing disposition")
    return dict(**totals, decisions=trace, attempts=attempts,
                dispositions=dispositions)


def calculate(fixture, data):
    card = data["rate_card.json"]
    return dict(baseline=run(fixture, card, False),
                candidate=run(fixture, card, True))


if __name__ == "__main__":
    raise SystemExit(cli(4, calculate))
