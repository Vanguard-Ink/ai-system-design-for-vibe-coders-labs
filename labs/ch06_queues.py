"""Replay size-or-age batches and item-level completion."""

from heapq import heappop, heappush
from itertools import count

from .provider import rates
from .replay import cli, integer, require, roster


def run(fixture, card, max_age):
    ROWS = fixture["rows"]
    roster(ROWS, 4, 1)
    ITEM_RESULTS = fixture["item_results"]
    offered_ids = {jid for _, _, jid, _ in ROWS if jid}
    require(set(ITEM_RESULTS) == offered_ids, "job reference")
    require(all(s == "complete" or s.startswith("failed:")
                for s in ITEM_RESULTS.values()), "job result")
    sources = {}
    for at, rid, jid, source in ROWS:
        integer(at)
        if jid is not None:
            require(sources.setdefault(jid, source) == source,
                    "conflicting job identity")
    cap = integer(fixture["cap_ud"])
    if max_age is not None:
        integer(max_age)
    MAX_QUEUE = integer(fixture["max_queue"])
    BATCH_SIZE = integer(fixture["batch_size"])
    require(BATCH_SIZE > 0, "invalid batch size")
    RATE = rates(card)["full"]
    DELIVERY = card["delivery_ms"]
    LIVE_QUOTE = card["attempt_maxima"]["swift"]
    LIVE_LIMIT = 900
    decisions, attempts = [], []
    events, waiting = [], []
    jobs = {}
    serial = count()
    held = spent = batches = live_calls = 0
    live_answers = overflow = duplicates = 0

    def schedule(at, priority, kind, data=None):
        heappush(events, (at, priority, next(serial), kind, data))

    def trace(*fields):
        decisions.append(list(fields))

    for at, rid, jid, source in ROWS:
        schedule(at, 1, "arrival", (rid, jid, source))

    while events:
        now = events[0][0]
        while events and events[0][0] == now:
            _, _, _, kind, data = heappop(events)
            if kind == "finish":
                charge, items, rid = data
                if charge > held:
                    raise ValueError("charge exceeds hold")
                spent += charge
                held = 0
                if rid is not None:
                    trace(now, rid, "provider:ok", f"ud={charge}")
                    schedule(now + DELIVERY, 0, "deliver", rid)
                for jid in items:
                    job = jobs[jid]
                    job["state"] = ITEM_RESULTS[jid]
                    job["ended"] = now
                    trace(now, jid, job["state"])
                if items:
                    trace(now, "batch:settled", f"ud={charge}")
                continue
            if kind == "deliver":
                live_answers += 1
                trace(now, data, "live:answer")
                continue
            if kind == "timer":
                continue

            rid, jid, source = data
            if jid is None:
                if held:
                    trace(now, rid, "review:slot")
                elif spent + LIVE_QUOTE > cap:
                    trace(now, rid, "review:spend")
                else:
                    held = LIVE_QUOTE
                    live_calls += 1
                    trace(now, rid, "live:start", f"hold={held}")
                    duration = 650
                    if duration > LIVE_LIMIT:
                        raise ValueError("live quote exceeded")
                    attempts.append(dict(aid=f"{rid}:1",
                                         members=[rid],
                                         start=now,
                                         end=now+duration,
                                         ud=4*RATE,
                                         rate=card["revision"]))
                    schedule(now + duration, 0, "finish",
                             (4 * RATE, [], rid))
                continue

            if jid in jobs:
                job = jobs[jid]
                if source != job["source"]:
                    trace(now, rid, jid, "conflict")
                else:
                    duplicates += 1
                    trace(now, rid, jid, "duplicate",
                          f"ack={job['ack']}", job["state"],
                          f"end={job['ended']}")
            elif len(waiting) >= MAX_QUEUE:
                overflow += 1
                trace(now, rid, jid, "overflow")
            else:
                jobs[jid] = dict(ack=now, arrival=now,
                                 source=source,
                                 state="queued", ended=None)
                waiting.append(jid)
                depth = len(waiting)
                trace(now, rid, jid, "ack", f"depth={depth}")
                if max_age is not None:
                    schedule(now + max_age, 2, "timer")

        if held or not waiting:
            continue
        age = now - jobs[waiting[0]]["ack"]
        full = len(waiting) >= BATCH_SIZE
        due = max_age is not None and age >= max_age
        if not (full or due):
            continue
        items = waiting[:BATCH_SIZE]
        del waiting[:len(items)]
        quote = (1 + 2 * len(items)) * RATE
        if spent + quote > cap:
            for jid in items:
                jobs[jid]["state"] = "failed:spend"
                jobs[jid]["ended"] = now
                trace(now, jid, "failed:spend")
            continue
        held = quote
        batches += 1
        for jid in items:
            jobs[jid]["state"] = "running"
        trigger = "size" if full else "age"
        trace(now, "batch:start", trigger, ",".join(items),
              f"oldest_ms={age}", f"hold={held}")
        attempts.append(dict(aid=f"batch:{batches}",
                             members=items, start=now,
                             end=now+500, ud=quote,
                             rate=card["revision"],
                             outcomes={j: ITEM_RESULTS[j]
                                       for j in items}))
        schedule(now + 500, 0, "finish", (quote, items, None))

    complete = failed = on_time = 0
    for job in jobs.values():
        if job["state"] == "complete":
            complete += 1
            elapsed = job["ended"] - job["arrival"]
            on_time += elapsed <= card["job_deadline_ms"]
        failed += job["state"].startswith("failed:")
    pending = len(jobs) - complete - failed
    states = {}
    for jid in sorted(offered_ids):
        job = jobs.get(jid, {"state": "overflow"})
        state = job["state"]
        if state == "complete":
            elapsed = job["ended"] - job["arrival"]
            if elapsed > card["job_deadline_ms"]:
                state = "late"
        states[jid] = state
    job_times = {jid: dict(ack=j["ack"], arrival=j["arrival"],
                          end=j["ended"])
                 for jid, j in jobs.items()}
    return dict(live=live_answers, live_offered=sum(
                    jid is None for _, _, jid, _ in ROWS),
                live_calls=live_calls, batches=batches,
                spent_ud=spent, acked=len(jobs),
                complete=complete,
                failed=failed, pending=pending, overflow=overflow,
                dup=duplicates, on_time=on_time,
                offered_jobs=len(offered_ids),
                late=complete-on_time,
                states=states, job_times=job_times,
                decisions=decisions,
                attempts=attempts)


def calculate(fixture, data):
    card = data["rate_card.json"]
    return dict(baseline=run(fixture, card, None),
                candidate=run(fixture, card, fixture["max_age"]))


if __name__ == "__main__":
    raise SystemExit(cli(6, calculate))
