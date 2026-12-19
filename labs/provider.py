"""Fixed-point charge and allowance helpers."""

from .replay import integer, require


def rates(card):
    return {row["id"]: row["ud"] for row in card["rows"]}


def charge(units, rate):
    return integer(units) * integer(rate)


def quote_check(elapsed, cost, limit, maximum):
    require(integer(elapsed) <= integer(limit)
            and integer(cost) <= integer(maximum),
            "result exceeds attempt quote")


def ready_at(history, scopes, now, units, windows):
    earliest = now
    for scope in scopes:
        window, requests, usage = windows[scope]
        if requests < 1 or units > usage:
            return None
        rows = history[scope]
        rows[:] = [(t, u) for t, u in rows if t + window > now]
        used = sum(u for _, u in rows)
        active = len(rows)
        for start, reserved in rows:
            if active + 1 <= requests and used + units <= usage:
                break
            earliest = max(earliest, start + window)
            active -= 1
            used -= reserved
    return earliest


def aligned_key(scope, now, window=1000):
    return scope, now // window


def fits(counters, scope, now, units, limits, window=1000):
    starts, used = counters.get(aligned_key(scope, now, window),
                                (0, 0))
    requests, capacity = limits[scope]
    return starts < requests and used + units <= capacity


def reserve(counters, scope, now, units, window=1000):
    key = aligned_key(scope, now, window)
    starts, used = counters.get(key, (0, 0))
    counters[key] = (starts + 1, used + units)


def scripted(rows, ids, key_width):
    result = {}
    for row in rows:
        key = tuple(row[:key_width])
        require(key not in result, "duplicate attempt ID")
        require(key[0] in ids, "dangling attempt reference")
        result[key] = tuple(row[key_width:])
    return result
