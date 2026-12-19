"""Read immutable fixture inputs and order virtual events."""

import argparse
import hashlib
import heapq
import itertools
import json
from pathlib import Path
import sys

from .reporting import display


ROOT = Path(__file__).resolve().parents[1] / "fixtures"
FILES = (
    "workload.json", "rate_card.json", "model_cases.json",
    "option_profiles.json",
) + tuple(f"paper_cases/ch{i:02}.json" for i in range(1, 12))


def read(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream, object_pairs_hook=unique_object,
                         parse_constant=reject_constant)


def reject_constant(value):
    raise ValueError(f"invalid JSON number: {value}")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value):
    require(type(value) is int and value >= 0,
            "expected nonnegative integer")
    return value


def unique(values):
    values = list(values)
    require(len(values) == len(set(values)), "duplicate ID")
    return set(values)


def roster(rows, width, index=0):
    require(isinstance(rows, list), "expected roster")
    for row in rows:
        require(isinstance(row, list) and len(row) == width,
                "invalid roster row")
        require(isinstance(row[index], str) and row[index],
                "invalid roster ID")
    return unique(row[index] for row in rows)


def schema(data):
    require(isinstance(data, dict), "fixture must be an object")
    require(type(data.get("schema_version")) is int
            and data["schema_version"] == 1, "invalid schema")
    require(isinstance(data.get("revision"), str)
            and bool(data["revision"]), "missing revision")
    require(isinstance(data.get("rows"), list), "missing rows")
    return data


def load(root=ROOT):
    manifest = read(root / "manifest.json")
    require(manifest["schema_version"] == 1, "manifest schema")
    entries = manifest["fixtures"]
    require(set(entries) == set(FILES), "manifest file set")
    data = {}
    for name in FILES:
        path = root / name
        content = path.read_bytes()
        entry = entries[name]
        digest = hashlib.sha256(content).hexdigest()
        require(digest == entry["sha256"], f"checksum: {name}")
        item = schema(read(path))
        require(item["revision"] == entry["revision"],
                f"revision: {name}")
        require(len(item["rows"]) == entry["row_count"],
                f"row count: {name}")
        if name == "workload.json":
            require(len(item["rows"]) * item["waves"] ==
                    entry["expanded_count"], "expanded row count")
        data[name] = item
    validate_rates(data["rate_card.json"])
    validate_identities(data)
    return data


def script_refs(rows, ids):
    unique(tuple(row[:2]) for row in rows)
    require(all(row[0] in ids for row in rows),
            "dangling attempt reference")


def validate_identities(data):
    for name in ("rate_card", "model_cases", "option_profiles"):
        unique(r["id"] for r in data[name+".json"]["rows"])
    unique(r["pos"] for r in data["workload.json"]["rows"])
    widths = {1: (3, 0), 3: (6, 0), 4: (4, 0), 5: (5, 0),
              6: (4, 1), 7: (5, 1), 8: (6, 0), 10: (2, 1)}
    for n, (width, index) in widths.items():
        paper = data[f"paper_cases/ch{n:02}.json"]
        ids = roster(paper["rows"], width, index)
        if n == 1:
            roster(paper["attempts"], 6)
            require(all(row[1] in ids
                        for row in paper["attempts"]),
                    "dangling attempt reference")
        if n in (4, 7):
            script_refs(paper["script"], ids)
    unique(data["paper_cases/ch02.json"]["rows"])
    events = data["paper_cases/ch09.json"]["rows"]
    ids = unique(fields[0] for _, kind, fields in events
                 if kind == "admit")
    feedback = {}
    for _, kind, fields in events:
        if kind == "feedback":
            eid, rid, vote = fields
            require(rid in ids, "dangling feedback request")
            require(feedback.setdefault(eid, (rid, vote)) ==
                    (rid, vote), "conflicting feedback identity")
    for _, kind, fields in events:
        if kind == "review":
            require(fields[0] in feedback, "dangling review")
    positions = data["paper_cases/ch11.json"]["rows"]
    unique(r["pos"] for r in positions)


def validate_rates(card):
    require(card["unit"] == "microdollar"
            and card["currency"] == "USD", "invalid rate unit")
    ids = unique(r["id"] for r in card["rows"])
    require(ids == {"full", "prefix"}, "rate coverage")
    for row in card["rows"]:
        integer(row["ud"])
    for key in ("attempt_limit", "per_request_ud", "delivery_ms",
                "live_deadline_ms", "job_deadline_ms",
                "aligned_window_ms", "p95_limit_ms"):
        integer(card[key])
    for value in card["attempt_maxima"].values():
        integer(value)
    require(0 < card["attempt_limit"] <= 2,
            "invalid attempt limit")
    require(card["aligned_window_ms"] > 0, "invalid window")
    require(set(card["attempt_maxima"]) ==
            {"swift", "relay", "frontier", "batch"},
            "missing attempt maximum")
    for window, starts, units in card["rolling_windows"].values():
        require(integer(window) > 0, "invalid window")
        integer(starts)
        integer(units)


class Clock:
    def __init__(self):
        self.events = []
        self.serial = itertools.count()

    def schedule(self, at, event, data=None, priority=0):
        integer(at)
        row = (at, priority, next(self.serial), event, data)
        heapq.heappush(self.events, row)

    def pop(self):
        at, _, _, event, data = heapq.heappop(self.events)
        return at, event, data

    def __bool__(self):
        return bool(self.events)


def cli(chapter, calculate, sale=False):
    parser = argparse.ArgumentParser()
    cases = ("paper", "sale") if sale else ("paper",)
    parser.add_argument("--case", choices=cases, default="paper")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fixture", type=Path)
    args = parser.parse_args()
    name = f"paper_cases/ch{chapter:02}.json"
    if args.case == "sale":
        name = "workload.json"
    try:
        path = args.fixture
        root = path if path and path.is_dir() else ROOT
        data = load(root)
        if path and not path.is_dir():
            override = schema(read(path))
            require(set(data[name]) <= set(override),
                    "missing fixture field")
            data[name] = override
            validate_identities(data)
        result = calculate(data[name], data)
        result["scenario"] = data[name]["revision"]
        result["case"] = args.case
        result["fixture_revisions"] = {
            k: v["revision"] for k, v in data.items()
        }
        result["compared_policies"] = [
            "baseline-1", "policy-3"
        ]
        display(result, args.json)
    except (OSError, ValueError, TypeError, KeyError,
            IndexError, AttributeError, ZeroDivisionError) as err:
        print(f"invalid fixture: {err}", file=sys.stderr)
        return 2
    return 0
