"""Reconcile latency and spend over the assigned roster."""

from .provider import charge, rates
from .replay import cli, integer, require, roster
from .reporting import p95


def report(requests, attempts, rate, card, horizon):
    ids = roster(requests, 3)
    roster(attempts, 6)
    arrivals = {rid: integer(at) for rid, at, _ in requests}
    totals = dict.fromkeys(ids, 0)
    missing = []
    trace = []
    for aid, rid, start, end, status, units in attempts:
        require(rid in arrivals, "dangling attempt reference")
        require(arrivals[rid] <= integer(start) <= integer(end),
                "invalid attempt times")
        require(status in ("answer", "timeout", "429"),
                "invalid attempt outcome")
        cost = None
        if units is None or rate is None:
            missing.append(aid)
        else:
            cost = charge(units, rate)
            totals[rid] += cost
        trace.append(dict(aid=aid, rid=rid, start=start, end=end,
                          status=status, units=units, ud=cost,
                          rate=card["revision"]))
    times = []
    dispositions = {}
    deadline = card["live_deadline_ms"]
    for rid, arrival, end in requests:
        if end is not None:
            require(integer(end) >= arrival, "invalid end time")
        if end is None or end > horizon:
            dispositions[rid] = "pending"
        else:
            ms = end - arrival
            times.append(ms)
            dispositions[rid] = (
                "answer" if ms <= deadline else "late"
            )
    live = len(requests)
    misses = live - sum(ms <= deadline for ms in times)
    latency = p95(times)
    spend = sum(totals.values())
    cap = card["per_request_ud"] * live
    passed = (latency is not None
              and latency <= card["p95_limit_ms"]
              and misses * 100 <= live and spend <= cap
              and not missing)
    return dict(p95_ms=latency, completed=len(times), live=live,
                deadline_misses=misses, known_ud=spend,
                cap_ud=cap, missing=missing,
                decision="PASS" if passed else "HOLD",
                dispositions=dispositions, attempts=trace)


class Ledger:
    def __init__(self, cap):
        self.cap = integer(cap)
        self.held = {}
        self.charges = {}
        self.unknown = set()
        self.committed_ud = 0
        self.reserved_ud = 0

    def reserve(self, aid, maximum):
        integer(maximum)
        used = self.committed_ud + self.reserved_ud
        if aid in self.held or aid in self.charges:
            return "duplicate"
        if self.unknown:
            return "usage_hold"
        if used + maximum > self.cap:
            return "cap"
        self.held[aid] = maximum
        self.reserved_ud += maximum
        return "reserved"

    def settle(self, aid, cost):
        require(aid in self.held, "missing reservation")
        if cost is None:
            self.unknown.add(aid)
            return
        require(integer(cost) <= self.held[aid],
                "charge exceeds reservation")
        self.reserved_ud -= self.held.pop(aid)
        self.charges[aid] = cost
        self.committed_ud += cost
        self.unknown.discard(aid)


def demo(cap, maximum, first_charge):
    ledger = Ledger(cap)
    decisions = {}
    for aid, quote in (("a1", 18000), ("a2", 22000)):
        decisions[aid] = ledger.reserve(aid, quote)
    for aid, cost in (("a1", first_charge), ("a2", 20000)):
        if aid in ledger.held:
            ledger.settle(aid, cost)
    decisions["a3"] = ledger.reserve("a3", maximum)
    return dict(decisions=decisions,
                known_ud=sum(ledger.charges.values()),
                held_ud=sum(ledger.held.values()))


def calculate(fixture, data):
    card = data["rate_card.json"]
    rate = rates(card)["full"]
    rows, attempts = fixture["rows"], fixture["attempts"]
    horizon = integer(fixture["horizon"])
    baseline = report(rows, attempts, rate, card, horizon)
    partial = [row if row[0] != "a3" else [*row[:-1], None]
               for row in attempts]
    reclaim = integer(fixture["queue_reclaim_ms"])
    changed = [[rid, at, end - reclaim if rid == "r02" else end]
               for rid, at, end in rows]
    calls = []
    for aid, rid, start, end, status, units in attempts:
        offset = reclaim if aid == "a2" else 0
        calls.append([aid, rid, start-offset, end-offset,
                      status, units])
    candidate = report(changed, calls, rate, card, horizon)
    cap = baseline["cap_ud"]
    maximum = fixture["proposed_max_ud"]
    return dict(baseline=baseline, candidate=candidate,
                missing_usage=report(rows, partial, rate,
                                     card, horizon),
                settled=demo(cap, maximum, 12000),
                unresolved=demo(cap, maximum, None),
                horizon_ms=horizon)


if __name__ == "__main__":
    raise SystemExit(cli(1, calculate))
