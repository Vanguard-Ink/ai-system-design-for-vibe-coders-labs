"""Enforce one gateway contract for cached and deferred work."""

from types import MappingProxyType

from .ch03_routing import allowed
from .ch05_caching import scope_for
from .provider import quote_check, rates, scripted
from .replay import cli, integer, require, roster


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({
            k: freeze(v) for k, v in value.items()
        })
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def admit(tenant, kind, source, question, policy,
          tenants=("north",)):
    return (
        tenant in tenants and kind in policy["routes"]
        and isinstance(source, str) and bool(source.strip())
        and isinstance(question, str) and bool(question.strip())
    )


def cache_key(tenant, kind, source, question, policy, prompt):
    route = policy["routes"][kind][0]
    return scope_for(tenant, kind, source, prompt, policy["id"],
                     route), question


def output_ok(body, kind, source, policy):
    if not isinstance(body, dict):
        return False
    answer = body.get("answer")
    return (
        isinstance(answer, str) and bool(answer.strip())
        and body.get("status") == policy["labels"][kind]
        and body.get("source") == source
    )


class Gateway:
    def __init__(self, fixture, card, checked=True):
        self.policy = fixture["policy"]
        self.card = card
        self.prompt = fixture["prompt"]
        self.checked = checked
        self.ack_wait = integer(fixture["ack_wait_ms"])
        ids = roster(fixture["rows"], 5, 1)
        self.script = scripted(fixture["script"], ids, 2)
        require(all(route in self.policy["limits"]
                    for _, route in self.script),
                "dangling adapter route")
        key = cache_key("north", "catalog", "offer-a",
                        fixture["question"], self.policy,
                        self.prompt)
        self.cache = {key: (fixture["bad"], 1000)}
        self.spent = self.lookups = self.calls = 0
        self.busy_until = 0
        self.released = {}
        self.holds = {}
        self.held_candidates = {}
        self.dispositions = {}
        self.admitted = {}
        self.decisions = []
        self.attempts = []
        self.acks = []
        self.invalid_released = []

    def emit(self, now, rid, stage, reason):
        self.decisions.append(dict(ms=now, rid=rid, stage=stage,
                                   reason=reason))

    def hold(self, now, rid, reason):
        self.holds[rid] = reason
        self.dispositions[rid] = "hold:" + reason
        self.emit(now, rid, "terminal", "hold:" + reason)
        return now

    def finish(self, now, rid, kind, source, policy, origin,
               body, key):
        valid = output_ok(body, kind, source, policy)
        if not valid:
            if self.checked:
                self.held_candidates[rid] = (origin, body)
                if key is not None and origin == "cache":
                    self.cache.pop(key, None)
                return self.hold(now, rid, "contract")
            self.invalid_released.append(rid)
        if valid and key is not None and origin == "swift":
            self.cache[key] = (body.copy(), now + 1000)
        label = body.get("status", "invalid") if isinstance(
            body, dict) else "invalid"
        self.released[rid] = label
        self.dispositions[rid] = "release:" + label
        self.emit(now, rid, "release", origin)
        return now

    def admit_request(self, now, rid, tenant, kind, source,
                      question):
        require(rid not in self.admitted, "duplicate request")
        policy = freeze(self.policy)
        prompt = self.prompt
        self.emit(now, rid, "admit", policy["id"])
        if not admit(tenant, kind, source, question, policy):
            self.dispositions[rid] = "blocked:input"
            self.emit(now, rid, "terminal", "blocked:input")
            return None
        job = kind == "enrich"
        deadline = now + self.card[
            "job_deadline_ms" if job else "live_deadline_ms"
        ]
        snapshot = freeze(dict(
            policy=policy, prompt=prompt, tenant=tenant,
            kind=kind, source=source, question=question,
            deadline=deadline, arrival=now
        ))
        self.admitted[rid] = snapshot
        if job:
            self.acks.append(rid)
            self.emit(now, rid, "queue", "ack")
        return snapshot

    def dispatch(self, now, rid, snapshot):
        require(rid not in self.dispositions,
                "duplicate dispatch")
        policy = snapshot["policy"]
        kind, source = snapshot["kind"], snapshot["source"]
        job = kind == "enrich"
        delivery = 0 if job else self.card["delivery_ms"]
        key = None
        if kind == "catalog":
            self.lookups += 1
            key = cache_key(snapshot["tenant"], kind, source,
                            snapshot["question"], policy,
                            snapshot["prompt"])
            entry = self.cache.get(key)
            if entry and now < entry[1]:
                return self.finish(now+delivery, rid, kind,
                                   source, policy, "cache",
                                   entry[0], key)
        for index, route in enumerate(
                policy["routes"][kind][:policy["attempts"]], 1):
            limit, quote = policy["limits"][route]
            if now < self.busy_until:
                return self.hold(now, rid, "slot")
            if not allowed(now, limit, delivery,
                           snapshot["deadline"]):
                return self.hold(now, rid, "deadline")
            if self.spent + quote > policy["cap"]:
                return self.hold(now, rid, "spend")
            status, elapsed, units, body = self.script[rid, route]
            require(status in ("ok", "timeout", "invalid"),
                    "invalid adapter outcome")
            cost = integer(units) * rates(self.card)["full"]
            quote_check(elapsed, cost, limit, quote)
            self.calls += 1
            end = now + elapsed
            self.attempts.append(dict(
                aid=f"{rid}:{index}", rid=rid, route=route,
                start=now, end=end, status=status, ud=cost,
                reserved_ud=quote, rate=self.card["revision"],
                policy=policy["id"], prompt=snapshot["prompt"]
            ))
            now = self.busy_until = end
            self.spent += cost
            self.emit(now, rid, "provider", status)
            if status == "ok":
                return self.finish(now+delivery, rid, kind,
                                   source, policy, route,
                                   body, key)
            if status != "timeout":
                break
        return self.hold(now, rid, "attempts")

    def handle(self, now, rid, tenant, kind, source, question):
        snapshot = self.admit_request(now, rid, tenant, kind,
                                      source, question)
        if snapshot is None:
            return now
        if kind == "enrich":
            now += self.ack_wait
        return self.dispatch(now, rid, snapshot)


def run(fixture, card, checked):
    gateway = Gateway(fixture, card, checked)
    for now, rid, kind, source, question in fixture["rows"]:
        gateway.handle(integer(now), rid, "north", kind,
                       source, question)
    return dict(offered=len(fixture["rows"]),
                lookups=gateway.lookups, calls=gateway.calls,
                spent_ud=gateway.spent,
                released=len(gateway.released),
                holds=gateway.holds,
                hold_origins={rid: rec[0] for rid, rec in
                              gateway.held_candidates.items()},
                invalid_released=gateway.invalid_released,
                acks=gateway.acks, decisions=gateway.decisions,
                dispositions=gateway.dispositions,
                attempts=gateway.attempts)


def calculate(fixture, data):
    card = data["rate_card.json"]
    return dict(baseline=run(fixture, card, False),
                candidate=run(fixture, card, True))


if __name__ == "__main__":
    raise SystemExit(cli(7, calculate))
