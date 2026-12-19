"""Compare worker-local and shared allowance state."""

from collections import deque

from .ch05_caching import scope_for
from .provider import fits, reserve, rates
from .replay import cli, integer, require, unique


def run(fixture, card, workers, shared):
    TENANTS = ("north", "south")
    OFFERS = [tuple(row) for row in fixture["rows"]]
    unique(job[1] for job in OFFERS)
    require(all(job[0] in TENANTS for job in OFFERS), "tenant")
    duplicate = tuple(fixture["duplicate"])
    require(duplicate in OFFERS, "dangling duplicate")
    RATE = {"rc1": rates(card)["full"]}
    CAP_UD = card["per_request_ud"] * len(OFFERS)
    MAX_UD = card["attempt_maxima"]["swift"]
    CAP = integer(fixture["provider_starts"])
    require(integer(workers) > 0, "invalid worker count")
    unit_cap = integer(fixture["provider_units"])
    units = integer(fixture["attempt_units"])
    quota = integer(fixture["tenant_starts"])
    tenant_units = integer(fixture["tenant_units"])
    queue_limit = integer(fixture["queue_limit"])
    window = card["aligned_window_ms"]
    limits = {"sale": (CAP, unit_cap)}
    limits.update({t: (quota, tenant_units) for t in TENANTS})
    local_limits = {slot: (CAP, unit_cap)
                    for slot in range(workers)}
    counters, local = {}, {}
    decisions, attempts = [], []

    def emit(*fields):
        decisions.append(list(fields))
    queues = {t: deque() for t in TENANTS}
    fifo = deque()
    seen, claimed, done = set(), set(), set()
    declined = set()
    held, ledger = {}, {}
    declines = dict.fromkeys(TENANTS, 0)
    for job in OFFERS + [duplicate]:
        if job in seen:
            emit("duplicate", job[1])
            continue
        seen.add(job)
        tenant, rid = job
        queue = queues[tenant] if shared else fifo
        limit = queue_limit if shared else 4
        if len(queue) >= limit:
            declines[tenant] += 1
            declined.add(job)
            continue
        queue.append(job)

    emit("workers", workers, "shared", shared)
    emit("declines", declines["north"], declines["south"])
    waiting = ([len(queues[t]) for t in TENANTS] if shared
               else [sum(job[0] == t for job in fifo)
                     for t in TENANTS])
    emit("waiting north/south", waiting)
    cursor = 0
    rejected = peaks = 0
    deadline = card["live_deadline_ms"]
    for now in range(0, deadline+500, 500):
        # Every occupied slot finishes at the next tick.
        for key, billed in held.items():
            ledger[key] = billed * RATE["rc1"]
            if billed:
                done.add(key[:2])
        held.clear()
        if now+500 > deadline:
            break
        for slot in range(workers):
            spent = sum(ledger.values())
            if spent + len(held) * MAX_UD + MAX_UD > CAP_UD:
                continue
            if shared:
                if not fits(counters, "sale", now, units, limits,
                            window):
                    continue
                for offset in range(len(TENANTS)):
                    idx = (cursor + offset) % len(TENANTS)
                    tenant = TENANTS[idx]
                    if queues[tenant] and fits(
                            counters, tenant, now, units, limits,
                            window):
                        job = queues[tenant].popleft()
                        cursor = (idx + 1) % len(TENANTS)
                        reserve(counters, tenant, now, units,
                                window)
                        break
                else:
                    continue
            else:
                if not fifo or not fits(
                        local, slot, now, units, local_limits,
                        window):
                    continue
                job = fifo.popleft()
                reserve(local, slot, now, units, window)

            require(job not in claimed, "duplicate claim")
            claimed.add(job)
            key = (*job, 1)  # Tenant, request, attempt number.
            if fits(counters, "sale", now, units, limits, window):
                reserve(counters, "sale", now, units, window)
                held[key] = 4
                status = "answer"
            else:
                held[key] = 0
                rejected += 1
                status = "429"
            emit(now, slot + 1, job[1], status)
            attempts.append(dict(aid=f"{job[0]}:{job[1]}:1",
                                 tenant=job[0], rid=job[1],
                                 start=now, end=now+500,
                                 outcome=status,
                                 ud=held[key]*RATE["rc1"],
                                 rate=card["revision"]))
    for (scope_id, _), (starts, used) in counters.items():
        if scope_id == "sale":
            peaks = max(peaks, starts)

    require(not held and len(ledger) == len(claimed),
            "unsettled claims")
    misses = [sum(job[0] == tenant and job not in done
                  for job in OFFERS)
              for tenant in TENANTS]
    dispositions = {}
    for job in OFFERS:
        status = "missing"
        if job in done:
            status = "answer"
        elif job in declined:
            status = "declined:queue"
        dispositions[job[1]] = status
    return dict(misses=misses, upstream_429=rejected,
                done=len(done), spent_ud=sum(ledger.values()),
                offered=len(OFFERS), declines=declines,
                workers=workers, shared=shared, peak=peaks,
                decisions=decisions, attempts=attempts,
                dispositions=dispositions)


def scope(tenant, version):
    return scope_for(tenant, "catalog", "offer-a", version,
                     "policy-3", "swift")


def calculate(fixture, data):
    card = data["rate_card.json"]
    workers = fixture["workers"]
    warm = {scope("north", "p1"), scope("north", "p2")}
    probes = fixture["cache_probes"]
    probe_ids = unique(rid for rid, _ in probes)
    require(not probe_ids.intersection(r for _, r in
                                       fixture["rows"]),
            "duplicate probe ID")
    return dict(baseline=run(fixture, card, workers, False),
                candidate=run(fixture, card, workers, True),
                single_worker=run(fixture, card, 1, False),
                four_workers=run(fixture, card, 4, True),
                cache_probes={rid: "hit" if scope(t, "p1") in warm
                              else "miss" for rid, t in probes})


if __name__ == "__main__":
    raise SystemExit(cli(10, calculate))
