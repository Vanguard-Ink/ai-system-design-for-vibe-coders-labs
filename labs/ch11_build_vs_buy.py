"""Compare matched replay evidence and ownership profiles."""

from collections import Counter, deque, namedtuple
from copy import deepcopy
from hashlib import sha256

from .ch01_budget import Ledger
from .ch02_model_selection import select, validate
from .ch03_routing import allowed
from .ch05_caching import call, lookup, scope_for
from .ch07_gateway import admit, freeze, output_ok
from .provider import fits, reserve, rates, quote_check
from .replay import cli, integer, require, unique
from .reporting import p95, usd


TENANTS = ("north", "south")
FIELDS = ("quota", "trace", "rollback", "scope", "export",
          "owner")
OPTIONS = {"build", "buy", "hybrid"}
Row = namedtuple(
    "Row", "rid tenant kind arrival pos critical cache_miss"
)


def key(row):
    return row.tenant, row.rid


def scope(tenant, version):
    return scope_for(tenant, "catalog", "offer-a", version,
                     "policy-3", "swift")


def expand(fixture):
    positions = fixture["rows"]
    unique(r["pos"] for r in positions)
    waves = integer(fixture["waves"])
    first = integer(fixture["first_id"])
    interval = integer(fixture["wave_interval_ms"])
    require(waves > 0 and positions and interval > 0,
            "empty workload or invalid interval")
    result = []
    for i, item in enumerate(positions):
        require(integer(item["pos"]) == i, "position order")
        require(item["tenant"] in TENANTS, "unknown tenant")
        require(item["kind"] in ("catalog", "carrier", "job"),
                "unknown service class")
        require(type(item["critical"]) is bool and
                type(item["cache_miss"]) is bool,
                "invalid workload label")
        require(not item["critical"] or item["kind"] == "carrier",
                "invalid critical class")
    for w in range(waves):
        for i, item in enumerate(positions):
            rid = f"q{first + len(positions)*w + i}"
            result.append(Row(rid, item["tenant"], item["kind"],
                              w*interval, i, item["critical"],
                              item["cache_miss"]))
    unique(r.rid for r in result)
    return result


class Replay:
    def __init__(self, candidate, config, card, models, rows):
        self.candidate = candidate
        self.config = config
        self.card = card
        self.rows = rows
        self.counters, self.ledger = {}, {}
        self.active, self.results = [], {}
        self.counts, self.admitted = {}, {}
        self.acks = set()
        self.decisions = {}
        self.hits = self.lookups = 0
        self.prefix_hits = self.prefix_eligible = 0
        self.limits = config["limits"]
        require(set(self.limits) == {"sale", *TENANTS},
                "missing allowance scope")
        for starts, units in self.limits.values():
            integer(starts)
            integer(units)
        for value in config["queue_caps"].values():
            integer(value)
        integer(config["slots"])
        require(integer(config["baseline_group_size"]) > 0,
                "invalid baseline group size")
        integer(config["baseline_spacing_ms"])
        integer(config["batch_start_ms"])
        self.window = card["aligned_window_ms"]
        self.cap = min(integer(config["cap_ud"]),
                       card["per_request_ud"] * len(rows))
        baseline_cap = 10**18
        cap = self.cap if candidate else baseline_cap
        self.money = Ledger(cap)
        self.rate = rates(card)
        self.prefix = {"p1": "Answer from the supplied catalog."}
        self.warm_prefix = {("sale", "swift", self.prefix["p1"])}
        table = {}
        for kind in ("catalog", "carrier"):
            result = select(models, models["profiles"], kind)
            table[kind] = result["export"]
        table["job"] = ["batch"]
        self.policy = freeze({"id": "policy-3", "routes": table})
        self.hint = integer(config["retry_hint_ms"])
        upstream_ms = integer(config["upstream_429_ms"])
        require(config["retry_earliest_offset_ms"] ==
                upstream_ms + self.hint, "invalid retry offset")
        self.tick = integer(config["dispatch_tick_ms"])
        require(self.tick > 0, "invalid dispatch tick")

    @property
    def spent(self):
        return self.money.committed_ud

    def record(self, row, now, stage, reason):
        self.decisions.setdefault(key(row), []).append(
            [now, stage, reason]
        )

    def settle(self, now):
        remaining = []
        for end, aid, cost in self.active:
            if end <= now:
                self.money.settle(aid, cost)
            else:
                remaining.append((end, aid, cost))
        self.active = remaining

    def launch(self, rows, route, now):
        self.settle(now)
        first = rows[0]
        tenant = first.tenant
        require(all(r.tenant == tenant for r in rows),
                "cross-tenant batch")
        rate = self.rate["full"]
        if route == "batch":
            units = 1 + 2 * len(rows)
            billed_units = units
            maximum = cost = units * rate
            duration = 500
        else:
            units, maximum, cost, duration = (
                self.config["routes"][route]
            )
            billed_units = self.config["billable_units"][route]
            if route != "swift":
                require(cost == billed_units * rate,
                        "route charge disagrees with rate card")
            for value in (units, maximum, cost, billed_units,
                          duration):
                integer(value)
        retry = route == "frontier" and self.candidate
        if retry:
            duration = self.config["fallback_duration_ms"]
        # Actual sale latency already includes delivery for live.
        limits = self.config["policy_provider_limits"]
        delivery = (0 if route == "batch"
                    else self.card["delivery_ms"])
        deadline = self.card[
            "job_deadline_ms" if route == "batch" else
            "live_deadline_ms"
        ]
        reason = None
        if self.candidate:
            if route not in self.policy["routes"][first.kind]:
                reason = "eligibility"
            elif not allowed(now, duration, 0,
                             first.arrival+deadline):
                reason = "deadline"
            elif len(self.active) >= self.config["slots"]:
                reason = "slot"
            elif not self.fits("sale", now, units):
                reason = "capacity"
            elif not self.fits(tenant, now, units):
                reason = "tenant_capacity"
            elif any(self.counts.get(key(r), 0) >=
                     self.card["attempt_limit"] for r in rows):
                reason = "attempts"
        number = self.counts.get(key(first), 0) + 1
        aid = (*key(first), number)
        if reason is None:
            result = self.money.reserve(aid, maximum)
            if result != "reserved":
                reason = result
        if reason is not None:
            self.record(first, now, "dispatch", "wait:" + reason)
            return "wait"
        prefix_eligible = prefix_hit = False
        if self.candidate and route == "swift":
            prefix_eligible, prefix_hit, cost = call(
                scope(tenant, "p1"), self.warm_prefix, True,
                self.prefix, self.rate, 3
            )
            self.prefix_eligible += prefix_eligible
            self.prefix_hits += prefix_hit
            require(cost == self.config["routes"][route][2],
                    "prefix charge disagrees with rate card")
        for row in rows:
            k = key(row)
            require(k not in self.results, "duplicate result")
            self.counts[k] = self.counts.get(k, 0) + 1
        status = "answer"
        if self.fits("sale", now, units):
            reserve(self.counters, "sale", now, units,
                    self.window)
            if self.candidate:
                reserve(self.counters, tenant, now, units,
                        self.window)
        else:
            status = "429"
        if first.critical and route == "relay":
            status = "429"
        if status == "429":
            cost = 0
            billed_units = 0
            duration = self.config["upstream_429_ms"]
        elif retry and first.critical:
            status = "review"
        if self.candidate:
            quote_check(duration, cost, limits[route]+delivery,
                        maximum)
        else:
            require(integer(cost) <= maximum, "charge overflow")
        end = now + duration
        require(aid not in self.ledger, "duplicate attempt ID")
        self.ledger[aid] = dict(
            members=tuple(map(key, rows)), route=route,
            start=now, end=end, status=status, ud=cost,
            rate=self.card["revision"], reserved_ud=maximum,
            allowed_units=units, billed_units=billed_units,
            prefix_eligible=prefix_eligible,
            prefix_hit=prefix_hit,
            item_outcomes={r.rid: status for r in rows}
        )
        if status == "429":
            self.ledger[aid]["hint_ms"] = self.hint
            self.ledger[aid]["earliest_retry_ms"] = end+self.hint
        self.active.append((end, aid, cost))
        for row in rows:
            self.record(row, now, "dispatch", route)
            self.record(row, end, "provider", status)
            if status != "429":
                self.release(row, end, status, route)
        return status

    def fits(self, scope_id, now, units):
        return fits(self.counters, scope_id, now, units,
                    self.limits, self.window)

    def release(self, row, end, status, origin):
        if self.candidate:
            expected = "review" if row.critical else "answer"
            source = ("offer-a" if row.kind == "catalog"
                      else row.rid)
            body = dict(answer="synthetic result", status=status,
                        source=source)
            contract = {"labels": {row.kind: expected}}
            if not output_ok(body, row.kind, source, contract):
                status = "hold:contract"
        self.results[key(row)] = (end, status)
        self.record(row, end, "terminal", status)


def replay(candidate, config, card, models, rows=None):
    rows = expand(config) if rows is None else rows
    sim = Replay(candidate, config, card, models, rows)
    horizon = config["waves"] * config["wave_interval_ms"]
    warm = {t: dict(id=f"warm:{t}", scope=scope(t, "p1"),
                    expires=horizon+1, answer="approved")
            for t in TENANTS}
    width = len(config["rows"])
    for start in range(0, len(rows), width):
        wave = rows[start:start+width]
        at = wave[0].arrival
        policy = "policy-3" if candidate else "baseline-1"
        for row in wave:
            sim.admitted[key(row)] = (at, "p1", policy)
            sim.record(row, at, "admit", policy)
        if not candidate:
            for i, row in enumerate(wave):
                delay = (i // config["baseline_group_size"] *
                         config["baseline_spacing_ms"])
                sim.launch([row], "frontier", at+delay)
            continue
        live = {t: deque() for t in TENANTS}
        jobs = {t: [] for t in TENANTS}
        for row in wave:
            tenant = row.tenant
            valid = admit(tenant, row.kind, row.rid, "fixture",
                          sim.policy, TENANTS)
            if not valid:
                sim.results[key(row)] = (at, "blocked:input")
                sim.record(row, at, "terminal", "blocked:input")
                continue
            if row.kind == "catalog":
                sim.lookups += 1
                entry = warm[tenant]
                scores = {entry["id"]: 0 if row.cache_miss else 1}
                reason, body = lookup(scope(tenant, "p1"), at,
                                      scores, [entry], 0.92)
                sim.record(row, at, "cache", reason)
                if body is not None:
                    sim.release(row, at+200, "answer", "cache")
                    sim.hits += 1
                    continue
            cap = config["queue_caps"][tenant]
            if len(live[tenant]) + len(jobs[tenant]) >= cap:
                sim.results[key(row)] = (at, "declined:queue")
                sim.record(row, at, "terminal", "declined:queue")
            elif row.kind == "job":
                jobs[tenant].append(row)
                sim.acks.add(key(row))
                sim.record(row, at, "queue", "ack")
            else:
                route = ("relay" if row.kind == "carrier"
                         else "swift")
                live[tenant].append(([row], route, at))
        batches = {t: deque() for t in TENANTS}
        size = integer(config["batch_size"])
        require(size > 0, "invalid batch size")
        for t in TENANTS:
            live[t] = deque(sorted(live[t],
                            key=lambda x: x[1] != "relay"))
            for i in range(0, len(jobs[t]), size):
                batch = jobs[t][i:i+size]
                batches[t].append((batch, "batch", at))
        for offset in range(0, card["job_deadline_ms"], sim.tick):
            pending = {t: [] for t in TENANTS}
            for queues in (live, batches):
                if (queues is batches and
                        offset < config["batch_start_ms"]):
                    continue
                while True:
                    progressed = False
                    for t in TENANTS:
                        if not queues[t]:
                            continue
                        group, route, earliest = queues[t][0]
                        now = at + offset
                        if now < earliest:
                            continue
                        status = sim.launch(group, route, now)
                        if status == "wait":
                            continue
                        queues[t].popleft()
                        progressed = True
                        if status == "429" and route == "relay":
                            arrive = now+config["upstream_429_ms"]
                            ready = arrive+sim.hint
                            latest = at+card["live_deadline_ms"]
                            latest -= (
                                config["policy_provider_limits"]
                                ["frontier"]+card["delivery_ms"]
                            )
                            sim.record(group[0], arrive, "retry",
                                       f"earliest={ready}")
                            if ready > latest:
                                row = group[0]
                                sim.results[key(row)] = (
                                    arrive, "hold:deadline"
                                )
                                sim.record(row, arrive,
                                           "terminal",
                                           "hold:deadline")
                            else:
                                pending[t].append(
                                    (group, "frontier", ready)
                                )
                    if not progressed:
                        break
            for t in TENANTS:
                live[t].extendleft(reversed(pending[t]))
            if not (any(live.values()) or any(batches.values())):
                break
    sim.settle(horizon)
    require(not sim.active, "unfinished attempt at horizon")
    return sim


def score(sim):
    roster = {key(r): r for r in sim.rows}
    times = []
    misses = jobs = reviews = critical_ok = 0
    complete_jobs = late_jobs = 0
    live_n = job_n = critical_n = 0
    dispositions = Counter()
    live_deadline = sim.card["live_deadline_ms"]
    job_deadline = sim.card["job_deadline_ms"]
    tenant_misses = dict.fromkeys(TENANTS, 0)
    for k, row in roster.items():
        end, status = sim.results.get(k, (None, "missing"))
        elapsed = None if end is None else end - row.arrival
        deadline = (job_deadline if row.kind == "job"
                    else live_deadline)
        late = (status in ("answer", "review") and
                elapsed is not None and elapsed > deadline)
        dispositions["late" if late else status] += 1
        if row.kind == "job":
            job_n += 1
            complete = status == "answer" and elapsed is not None
            complete_jobs += complete
            late_jobs += complete and late
            jobs += (status == "answer" and elapsed is not None
                     and 0 <= elapsed <= job_deadline)
            continue
        live_n += 1
        critical_n += row.critical
        if status == "answer" and elapsed is not None:
            times.append(elapsed)
        if status == "review":
            reviews += 1
            critical_ok += (row.critical and elapsed is not None
                            and 0 <= elapsed <= live_deadline)
        expected = "review" if row.critical else "answer"
        missed = (elapsed is None or
                  not 0 <= elapsed <= live_deadline
                  or status != expected)
        misses += missed
        tenant_misses[row.tenant] += missed
    latency = p95(times)
    ledger_ok = set(sim.admitted) == set(roster)
    counts = {}
    known_ud = 0
    missing = []
    for aid, record in sim.ledger.items():
        members = record["members"]
        charge = record["ud"]
        ledger_ok &= (charge is not None
                      and record["rate"] == sim.card["revision"]
                      and record["start"] <= record["end"]
                      and all(k in roster and k[0] == aid[0]
                              for k in members)
                      and members[0] == aid[:2])
        for k in members:
            counts[k] = counts.get(k, 0) + 1
        if charge is not None:
            known_ud += charge
        else:
            missing.append(str(aid))
    ledger_ok &= (sim.spent == known_ud and counts == sim.counts
                  and all(n <= sim.card["attempt_limit"]
                          for n in counts.values()))
    scope_ok = all(starts <= sim.limits[s][0]
                   and units <= sim.limits[s][1]
                   for (s, _), (starts, units)
                   in sim.counters.items())
    errors = sum(r["status"] == "429"
                 for r in sim.ledger.values())
    passed = (latency is not None
              and latency <= sim.card["p95_limit_ms"]
              and misses*100 <= live_n and jobs*100 >= 99*job_n
              and sim.spent <= sim.cap and ledger_ok and scope_ok
              and critical_ok == critical_n)
    return dict(offered=len(roster), hits=sim.hits,
                eligible_lookups=sim.lookups, p95_ms=latency,
                completed_live=len(times), assigned_live=live_n,
                misses=misses, jobs=jobs, assigned_jobs=job_n,
                complete_jobs=complete_jobs, late_jobs=late_jobs,
                tenant_misses=tenant_misses, acks=len(sim.acks),
                reviews=reviews, critical_ok=critical_ok,
                assigned_critical=critical_n,
                attempts=len(sim.ledger), upstream_429=errors,
                spent_ud=sim.spent, cap_ud=sim.cap,
                spend_usd=usd(sim.spent), known_ud=known_ud,
                missing_usage=missing,
                ledger_ok=bool(ledger_ok), scope_ok=scope_ok,
                prefix=[sim.prefix_hits, sim.prefix_eligible],
                dispositions=dict(dispositions),
                decision="PASS" if passed else "HOLD")


def quality(models):
    validate(models)
    counts = {}
    passed = True
    labels = models["release_labels"]
    require(set(labels) <= {r["id"] for r in models["rows"]},
            "dangling release label")
    for kind in ("catalog", "carrier", "job"):
        cases = [r for r in models["rows"] if r["intent"] == kind]
        seen = [labels.get(r["id"]) for r in cases]
        require(all(v is None or type(v) is bool for v in seen),
                "invalid release label")
        good = sum(v is True for v in seen)
        reviewed = sum(v is not None for v in seen)
        n = len(cases)
        critical = all(labels.get(r["id"]) is True
                       for r in cases if r["critical"])
        passed &= (n > 0 and reviewed == n and good*100 >= 95*n
                   and critical)
        counts[kind] = dict(acceptable=good, reviewed=reviewed,
                            assigned=n, critical_ok=critical)
    return dict(passed=bool(passed), slices=counts)


def choose(hours, controls, costs, workload_ok, quality_ok,
           api_ud):
    valid = (isinstance(controls, dict) and
             isinstance(costs, dict) and
             set(controls) == OPTIONS and set(costs) == OPTIONS
             and all(isinstance(v, (list, tuple))
                     and len(v) == len(FIELDS)
                     and all(x is None or type(x) is bool
                             for x in v)
                     for v in controls.values())
             and all(isinstance(v, (list, tuple)) and len(v) == 6
                     and all(type(x) is int and x >= 0 for x in v)
                     for v in costs.values()))
    if not valid:
        return dict(choice="HOLD",
                    reason="incomplete option evidence")
    integer(hours)
    integer(api_ud)
    missing = [f"{name}:{field}" for name, v in controls.items()
               for field, flag in zip(FIELDS, v) if flag is None]
    if missing:
        return dict(choice="HOLD", reason="missing evidence",
                    missing=missing)
    if not workload_ok or not quality_ok:
        return dict(choice="HOLD", reason="workload or quality")
    totals = []
    ineligible = {}
    for name, evidence in controls.items():
        if all(evidence):
            *fixed, hourly = costs[name]
            other = (sum(fixed) + hours*hourly)*1000000
            totals.append(dict(name=name, total_ud=other+api_ud,
                               total_usd=usd(other+api_ud),
                               api_ud=api_ud, other_ud=other))
        else:
            ineligible[name] = [field for field, flag
                                in zip(FIELDS, evidence)
                                if flag is False]
    totals.sort(key=lambda x: (x["total_ud"], x["name"]))
    choice = totals[0]["name"] if totals else "HOLD"
    reason = "ranked cost" if totals else "no eligible option"
    return dict(choice=choice, hours=hours, totals=totals,
                ineligible=ineligible, reason=reason)


def compare(options, workload_ok, quality_ok, api_ud):
    require(options["horizon_months"] == 12, "cost horizon")
    require(options["cost_unit"] == "USD", "cost unit")
    require(tuple(options["fields"]) == FIELDS, "option fields")
    unique(row["id"] for row in options["rows"])
    controls = {r["id"]: r.get("controls")
                for r in options["rows"]}
    controls = deepcopy(controls)
    responsibilities = {r["id"]: r.get("responsibilities")
                        for r in options["rows"]}
    for name, vector in controls.items():
        if isinstance(vector, list) and len(vector) == 6:
            details = responsibilities[name]
            owner = (details.get("incident_owner")
                     if isinstance(details, dict) else None)
            if vector[-1] is True and not owner:
                vector[-1] = None
    costs = {r["id"]: r.get("costs") for r in options["rows"]}
    initial = choose(10, controls, costs, workload_ok,
                     quality_ok, api_ud)
    resolved = deepcopy(controls)
    assumptions = {}
    if (initial.get("reason") != "incomplete option evidence"
            and "buy" in resolved):
        if resolved["buy"][-2] is None:
            resolved["buy"][-2] = False
            assumptions["buy:export"] = False
        if resolved["buy"][-1] is None:
            resolved["buy"][-1] = True
            assumptions["buy:owner"] = "confirmed in sensitivity"
    sensitivity = [choose(h, resolved, costs, workload_ok,
                          quality_ok, api_ud)
                   for h in (10, 20, 30)]
    without_scope = deepcopy(resolved)
    if initial.get("reason") != "incomplete option evidence":
        for value in without_scope.values():
            value[3] = False
    return dict(initial=initial, sensitivity=sensitivity,
                no_scope=choose(10, without_scope, costs,
                                workload_ok, quality_ok, api_ud),
                api_ud=api_ud, api_usd=usd(api_ud),
                horizon_months=12,
                sensitivity_assumptions=assumptions,
                responsibilities=responsibilities)


def samples(sim, full):
    result = {}
    for row in sim.rows:
        representative = row.pos in (0, 3, 4, 6, 40)
        if full or representative and row.arrival == 0:
            k = key(row)
            result[row.rid] = dict(
                result=sim.results.get(k, (None, "missing")),
                events=sim.decisions[k],
                admitted=sim.admitted[k]
            )
    return result


def calculate(fixture, data):
    config = {**data["workload.json"], **fixture}
    card = data["rate_card.json"]
    models = data["model_cases.json"]
    rows = expand(config)
    baseline = replay(False, config, card, models, rows)
    candidate = replay(True, config, card, models, rows)
    base_score = score(baseline)
    cand_score = score(candidate)
    reviewed = quality(models)
    ownership = compare(data["option_profiles.json"],
                        cand_score["decision"] == "PASS",
                        reviewed["passed"], candidate.spent*12)
    full = config["waves"] == 1
    sample = samples(candidate, full)
    traces = {str(aid): rec
              for aid, rec in candidate.ledger.items()
              if any(rid in sample for _, rid in rec["members"])}
    identity = "\n".join(r.rid for r in rows).encode("utf-8")
    return dict(baseline=base_score, candidate=cand_score,
                matched=set(baseline.admitted) ==
                        set(candidate.admitted),
                roster_sha256=sha256(identity).hexdigest(),
                horizon_ms=(config["waves"] *
                            config["wave_interval_ms"]),
                quality=reviewed, ownership=ownership,
                baseline_traces=samples(baseline, full),
                candidate_traces=sample,
                candidate_attempts=traces)


if __name__ == "__main__":
    raise SystemExit(cli(11, calculate, sale=True))
