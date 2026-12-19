"""Attribute feedback to the immutable admitted prompt."""

from collections import namedtuple
from hashlib import blake2s

from .ch05_caching import scope_for
from .provider import rates
from .replay import Clock, cli, integer, require, unique
from .ch07_gateway import freeze, output_ok


Snapshot = namedtuple(
    "Snapshot", "rid member bucket prompt scope started"
)


def bucket_for(tenant, member, salt="sale-returns-1"):
    data = f"{salt}:{tenant}:{member}".encode("utf-8")
    digest = blake2s(data, digest_size=4).digest()
    return int.from_bytes(digest, "big") % 100


def scope(kind, version):
    revision, route = (
        ("offer-a", "swift") if kind == "catalog"
        else ("ship-b", "relay")
    )
    return scope_for("north", kind, revision, version,
                     "policy-3", route)


def report(version, served, feedback, reviews, kind=None):
    selected = {rid for rid, (snap, end) in served.items()
                if snap.prompt == version
                and (kind is None or snap.scope[1] == kind)}
    events = {eid: (rid, vote)
              for eid, (rid, vote) in feedback.items()
              if rid in selected}
    covered = {rid for eid, (rid, vote) in events.items()
               if eid in reviews}
    pending = len(events.keys() - reviews.keys())
    critical = sum(reviews.get(eid) == "critical"
                   for eid in events)
    return dict(reviewed=len(covered), served=len(selected),
                events=len(events), pending=pending,
                critical=critical)


def replay(fixture, card, enforce=True):
    exposure = integer(fixture["exposure"])
    require(exposure <= 100, "invalid exposure")
    spent = 0
    admitted, served, feedback, reviews = {}, {}, {}, {}
    actions, decisions, attempts = [], [], []
    artifact = freeze(fixture["artifact"])
    rate = rates(card)["full"]
    cache = {}
    for version, text in fixture["seed_cache"].items():
        cache[scope("catalog", version), fixture["question"]] = (
            ("answer", "offer-a", text),
            integer(fixture["expiry"][version])
        )
    events = fixture["rows"]
    ids = unique(row[2][0] for row in events if row[1] == "admit")
    feedback_ids = {row[2][0] for row in events
                    if row[1] == "feedback"}
    clock = Clock()
    for at, event, fields in events:
        clock.schedule(at, event, fields)
    while clock:
        now, action, data = clock.pop()
        if action == "admit":
            rid, member, kind = data
            require(kind in ("catalog", "carrier"), "intent")
            bucket = bucket_for("north", member, fixture["salt"])
            version = "p2" if bucket < exposure else "p1"
            snap = Snapshot(rid, member, bucket, version,
                            scope(kind, version), now)
            admitted[rid] = snap
            decisions.append([now, rid, "admit", version, bucket])
            origin = "call"
            if kind == "catalog":
                key = (snap.scope, fixture["question"])
                entry = cache.get(key)
                if entry and now < entry[1]:
                    body, origin = entry[0], "hit"
                    elapsed, units = 200, 0
                else:
                    body = ("answer", "offer-a",
                            fixture["catalog_answer"])
                    elapsed, units = 850, 4
            else:
                text = fixture["guidance"][artifact[version][1]]
                body = ("review", "ship-b", text)
                elapsed, units = 900, 12
            clock.schedule(now+elapsed, "deliver",
                           (rid, origin, units, body))
            if origin == "call":
                attempts.append(dict(
                    aid=f"{rid}:1", rid=rid, prompt=version,
                    policy="policy-3", start=now,
                    end=now+elapsed, ud=units*rate,
                    rate=card["revision"]
                ))
        elif action == "deliver":
            rid, origin, units, body = data
            snap = admitted[rid]
            spent += units * rate
            kind = snap.scope[1]
            label, source, text = body
            contract = {"labels": {
                "catalog": "answer", "carrier": "review"
            }}
            payload = dict(answer=text, status=label,
                           source=source)
            if not output_ok(payload, kind, snap.scope[2],
                             contract):
                decisions.append([now, rid, "hold:contract"])
                continue
            if kind == "catalog" and origin == "call":
                cache[snap.scope, fixture["question"]] = (
                    body, now+1000
                )
            served[rid] = (snap, now)
            decisions.append([now, rid, "served", snap.prompt,
                              origin])
        elif action == "feedback":
            eid, rid, vote = data
            require(rid in ids, "dangling feedback request")
            require(vote in ("up", "down"), "invalid vote")
            if eid in feedback:
                require(feedback[eid] == (rid, vote),
                        "conflicting feedback identity")
                decisions.append([now, eid, "duplicate"])
                continue
            feedback[eid] = (rid, vote)
            version = (admitted[rid].prompt
                       if rid in served else None)
            decisions.append([now, eid, rid, version, vote,
                              "pending"])
        elif action == "review":
            eid, label = data
            require(eid in feedback_ids, "dangling review")
            require(eid not in reviews, "duplicate review")
            require(label in ("critical", "acceptable"),
                    "invalid review")
            reviews[eid] = label
            decisions.append([now, eid, "review", label])
        elif action == "decide":
            info = report("p2", served, feedback, reviews,
                          "carrier")
            choice = "keep"
            if info["critical"]:
                choice = "rollback" if enforce else "keep"
                if enforce:
                    exposure = 0
            elif (info["reviewed"] < 2 or
                  info["reviewed"] < info["served"] or
                  info["pending"]):
                choice = "hold"
            actions.append(dict(ms=now, choice=choice,
                                exposure=exposure, **info))
        else:
            raise ValueError("unknown event")
    by_request = {rid: dict(prompt=snap.prompt, scope=snap.scope,
                            admitted=snap.started, end=end,
                            bucket=snap.bucket)
                  for rid, (snap, end) in served.items()}
    joined = {eid: dict(rid=rid, vote=vote,
                        prompt=served[rid][0].prompt
                        if rid in served else None,
                        review=reviews.get(eid))
              for eid, (rid, vote) in feedback.items()}
    return dict(actions=actions, decisions=decisions,
                served=by_request, offered=len(ids),
                spent_ud=spent, feedback=joined,
                attempts=attempts,
                p1=report("p1", served, feedback, reviews),
                p2=report("p2", served, feedback, reviews),
                p2_carrier=report("p2", served, feedback, reviews,
                                  "carrier"))


def calculate(fixture, data):
    card = data["rate_card.json"]
    return dict(baseline=replay(fixture, card, False),
                candidate=replay(fixture, card,
                                 fixture["rollback"]))


if __name__ == "__main__":
    raise SystemExit(cli(9, calculate))
