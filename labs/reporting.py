"""Format the same calculated report for both CLI views."""

import json


def p95(times):
    times = sorted(times)
    rank = (95 * len(times) + 99) // 100
    return times[rank - 1] if rank else None


def usd(microdollars):
    cents = (microdollars + 5000) // 10000
    return f"{cents // 100}.{cents % 100:02}"


def display(result, as_json):
    if as_json:
        print(json.dumps(result, sort_keys=True, indent=2,
                         allow_nan=False))
        return
    for name in sorted(result):
        value = result[name]
        print(name)
        if isinstance(value, dict):
            for key in sorted(value):
                print(" ", key, json.dumps(value[key],
                                           sort_keys=True))
        else:
            print(" ", json.dumps(value, sort_keys=True))
