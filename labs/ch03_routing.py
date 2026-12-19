"""Bound fallback proposals before dispatch."""

from .provider import quote_check
from .replay import cli, integer, require, roster, unique


def allowed(now, limit, delivery, deadline):
    return now + limit + delivery <= deadline


def run(row, routes, quotes, card, check_time=True):
    rid, intent, queue_ms, cap, available, script = row
    now = integer(queue_ms)
    integer(cap)
    unique(available)
    spent = 0
    attempts = []
    reason = "uncertain_intent"
    terminal = "review"
    deadline = card["live_deadline_ms"]
    delivery = card["delivery_ms"]
    for model in routes.get(intent, ())[:card["attempt_limit"]]:
        limit, maximum = quotes[model]
        if check_time and not allowed(now, limit, delivery,
                                      deadline):
            reason = "deadline"
            break
        if model not in available:
            reason = "capacity"
            break
        if spent + maximum > cap:
            reason = "spend"
            break
        status, elapsed, cost = script[model]
        require(status in ("ok", "timeout", "invalid"),
                "invalid attempt outcome")
        quote_check(elapsed, cost, limit, maximum)
        aid = f"{rid}:{len(attempts)+1}"
        attempts.append(dict(aid=aid, rid=rid, model=model,
                             start=now, end=now+elapsed,
                             outcome=status, reserved_ud=maximum,
                             ud=cost, rate=card["revision"]))
        now += elapsed
        spent += cost
        reason = status
        if status == "ok":
            now += delivery
            terminal = "answer" if now <= deadline else "late"
            break
        if status != "timeout":
            break
    return dict(rid=rid, terminal=terminal, reason=reason,
                ms=now, calls=len(attempts), spent_ud=spent,
                attempts=attempts)


def calculate(fixture, data):
    rows = fixture["rows"]
    roster(rows, 6)
    routes, quotes = fixture["routes"], fixture["quotes"]
    for order in routes.values():
        unique(order)
        require(set(order) <= set(quotes), "dangling route")
    card = data["rate_card.json"]
    return {
        name: [run(row, routes, quotes, card, bounded)
               for row in rows]
        for name, bounded in (("baseline", False),
                              ("candidate", True))
    }


if __name__ == "__main__":
    raise SystemExit(cli(3, calculate))
