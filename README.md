# AI System Design for Vibe Coders Labs

Offline companion to *AI System Design for Vibe Coders: Route, Cache,
Scale, and Control Production AI Systems* by Nathan Tran (Book 05 of 08).

PulseGrid is a synthetic commerce and customer-operations system. The
eleven labs replay its paper exercises with a virtual clock, scripted
provider outcomes, fixed-point prices, and reviewed fixture labels.
All prices are synthetic USD microdollars (1 USD = 1,000,000).

## Quickstart

Use Python 3.11 or newer. Open a terminal in this repository's root
directory, then run:

```text
python --version
python -m labs.ch01_budget --case paper
python -m labs.ch05_caching --json
python -m labs.ch11_build_vs_buy --case sale --json
python -m unittest discover -s tests -v
```

No package installation, API keys, model downloads, accounts, or
network connection are required. The default case is `paper`.
Use `--json` to get the same calculation in a stable machine-readable
format. A valid simulation exits 0, including a reported HOLD.
Invalid arguments, corrupted fixtures, inconsistent identities,
and dangling references exit 2 with an explanation on stderr.

## Reading the fixtures

The fixtures are read relative to the repository. Each scenario has
its own virtual clock. Identical request IDs across chapters identify
separate experiments.

| File | What to inspect |
| --- | --- |
| `fixtures/manifest.json` | Schema version, scenario revisions, main roster row counts, and SHA-256 for all 15 data files. The manifest excludes its own hash. |
| `fixtures/rate_card.json` | rc1 full and prefix charge rates, attempt maxima, shared service targets, rolling and aligned allowance conventions. |
| `fixtures/model_cases.json` | C01 through C20, X01 through X20, critical X01, and E01 through E20 for the final release. JSON null represents a missing review. False represents a reviewed failure. |
| `fixtures/workload.json` | sale-1 template of 50 positions repeated in 1,000 waves. The expanded, ordered roster is q62 through q50061. |
| `fixtures/option_profiles.json` | Required controls, 12-month cost vectors in USD, and explicit synthetic ownership assumptions. |
| `fixtures/paper_cases/chNN.json` | The chapter's small roster, scripted timing, and experiment inputs. Chapter 11 uses one wave with 40 live and 10 enrichment requests. |

The loader checks the manifest before using built-in data. If you want
to change one paper input, copy its JSON to a separate location, edit
the copy in UTF-8, and give it a descriptive new revision. Pass that
file to the chapter using `--fixture PATH`. For example, after copying
ch05.json to my-ch05.json and changing threshold to 0.89:

```text
python -m labs.ch05_caching --fixture my-ch05.json --json
```

The file must retain the original schema and required fields. For
experiments involving shared rate, model, or option files, copy the
whole fixtures directory, edit the copy, and update the affected
manifest entry's revision, row_count (the length of rows), and
sha256 (hash of the actual UTF-8 bytes). Pass the copied directory as
`--fixture PATH`. The loader checks the complete alternate manifest.
To override sale-1 directly, use `--case sale --fixture PATH` with a
workload-format JSON file.

Git tracks these text files with LF endings so that a checkout on
Windows or another platform retains the fixture byte checksums.

## Chapter-by-chapter exercises

All commands below run from the repository root. Each experiment
changes one input in the copied paper fixture unless specified.

| Chapter and run command | Evidence to find | Experiment and expected effect |
| --- | --- | --- |
| 01 `python -m labs.ch01_budget` | PG-B01, r01 to r03, a1 to a4. Baseline p95 3,450 ms, 2/3 misses, 46,000 ud vs 45,000 cap. Timing candidate p95 3,000 ms, 1/3 misses, still HOLD. Missing usage preserves 32,000 known ud. | Change proposed_max_ud from 15,000 to 13,000. Settled admission reserves a3 exactly; unresolved a1 still produces usage_hold. |
| 02 `python -m labs.ch02_model_selection` | PG-S02, C/X cases. swift fails critical X01, relay has missing C20, exports catalog swift/frontier and carrier relay/frontier. | Set carrier_limit_ms to 1,600. Carrier export is relay only, because frontier's 1,750 ms exceeds the limit. |
| 03 `python -m labs.ch03_routing` | PG-R03, q1 to q9. q2 goes from 3,050 ms late to review at 1,950 ms, saving a call. q3 and q4 are stopped by capacity and spend. | Change q1's queue time (third row field) from 200 to 301 ms. The second attempt is denied on the deadline. At 300 ms it still fits. |
| 04 `python -m labs.ch04_rate_limits` | PG-A04, q1/q2/q8, sale and north rolling limits. 5 calls in each arm, upstream 429s 4 to 3, waits 0 to 2, spend 4,000 to 22,000 ud. | Set windows.sale's second value (request slots) to 0. The paced arm has zero calls, zero spend and three review:capacity outcomes. |
| 05 `python -m labs.ch05_caching` | PG-C05, entry-1 and q10 to q14. Four calls vs five, 13,250 vs 25,000 ud, response 1/5, wrong 0/1, prefix 3/4. | Set threshold to 0.89. Response hits rise to 2/5 with wrong 1/2. |
| 06 `python -m labs.ch06_queues` | PG-Q06, q16 to q24, j1 to j5. Four acknowledgements, three completions vs two, one failed item, one overflow, two repeated job submissions. | Set max_age to 29,501. j5 finishes 30,001 ms after arrival, so complete remains 3 and on_time drops to 2/5 with one late completion. |
| 07 `python -m labs.ch07_gateway` | PG-G07, q25 to q32, policy-3. q25 blocked before lookup, q26/q27 contract holds, q32 spend hold. Four releases on eight offered, five calls, 40,000 ud. | Change the seeded bad object to a valid answer with status answer and source offer-a. q26 releases from cache, raising released to five. |
| 08 `python -m labs.ch08_observability` | PG-T08, q33 to q44. Matched sale q37 to q44, p95 3,100 to 1,200 ms, misses 3/8 to 2/8, trace coverage 7/8. q42 path 2,200 + 700 + 200 = 3,100 ms. | Set wait_cap to 800. Sale p95 becomes 1,700 ms and two misses remain. |
| 09 `python -m labs.ch09_prompt_release` | PG-P09, q45 to q51 and e1 to e5. Hold at 1,450, rollback at 1,500, q48 and e4 retain p2, q50 uses p1. p2 carrier reviewed 2/3, pending 1, critical 2. | Set expiry.p1 to 1,550. q51 calls and ends at 2,400 ms, adding 4,000 ud. |
| 10 `python -m labs.ch10_tenants` | PG-T10, q52 to q59 plus repeat q58. Same two workers, 429s 2 to 0, done 2 to 4, misses north/south [4,2] to [4,0]. q60/q61 are cache-only probes. | Set workers to 1. Shared starts q52 at 0, q58 at 500, q53 at 1,000, q59 at 1,500 ms; completion count stays four. |
| 11 `python -m labs.ch11_build_vs_buy` | PG-O11, one matched 50-request wave. Check 40 live, 10 enrichment, one critical, 21 candidate attempts, 148,500 ud, and an initial option HOLD. | Add slots = 0 to the paper copy. Response hits still have evidence, but the dispatch limits force the workload and ownership decision to HOLD. |

Each report includes fixture revisions, compared policy IDs, the
observed counts and decisions, and relevant timings or charges.
Body text remains in synthetic inputs and transient checks. Routine
reports identify requests, versions, stages, reasons, and charges
without printing answer bodies. A denominator of zero is an empty
sample. An empty latency sample has JSON null p95.

## Full sale replay

```text
python -m labs.ch11_build_vs_buy --case sale --json
```

Both arms expand the same 50,000 IDs. The baseline uses one frontier
route; the candidate combines reviewed routes, scoped reuse, bounded
attempts, per-tenant queues, shared allowance, spend reservations,
immutable admission versions, and mandatory outcome checks.
The sale fixture uses scripted end-to-end durations when planning
dispatch. Provider limits and the 200 ms delivery allowance are
checked separately. The q65 429 arrives at 100 ms, the earliest retry
is 500 ms, and the next dispatch tick is 1,000 ms. Its review arrives
at 2,300 ms, within the live deadline.

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Assigned | 50,000 | 50,000 |
| Completed live p95 (ms) | 12,250 | 2,450 |
| Live deadline misses / 40,000 | 37,000 | 0 |
| Completed enrichment by 30 s / 10,000 | 9,000 | 10,000 |
| Background acknowledgements | 0 | 10,000 |
| Billed and unbilled attempts | 50,000 | 21,000 |
| Upstream 429 | 8,000 | 1,000 |
| Critical review receipts / 1,000 | 0 | 1,000 |
| Reconciled spend (USD) | 756.00 | 148.50 |

The candidate workload passes the synthetic targets: p95 <= 2,500 ms,
at most 1% live deadline misses, at least 99% of enrichment completed
by 30 seconds, and USD 750 total spend at the full scale. The reviewed
catalog, carrier, and enrichment cases have 19/20, 20/20, and 20/20
acceptable results. The option decision initially holds on missing
buy export and incident owner evidence. In the sensitivity scenario,
assume the export is confirmed absent and the owner is confirmed.
The annual API line is 12 x USD 148.50 = USD 1,782. Ranked eligible
options then select hybrid at 10 support hours (USD 19,782), tie at
20 hours (USD 21,282, build selected alphabetically), and select build
at 30 hours (USD 22,282). All options without tenant scope hold.

The smaller paper replay computes its own denominators and annual API
line, using its one-wave workload. The full sale command summarizes the
complete population and displays representative traces.

## Evidence and release decisions

Run the complete test suite before relying on an experiment:

```text
python -m unittest discover -s tests -v
```

Local verification used Python 3.11.15 and 3.12.13. All 50 tests
passed on each interpreter, with provider credential variables
absent and Python socket operations blocked by an audit hook.
All 12 chapter/case combinations produced identical text and JSON
across repeated runs and both interpreters. The fixture file bytes
and working files remained unchanged during the checks.

The simulations can reproduce an incident and demonstrate policy
behavior under explicitly declared inputs. PASS and HOLD are
simulator dispositions. An actual release or purchasing decision
requires verified production data, reviewed quality labels, validated
controls, incident responsibilities and an authorized release owner.

Source code and fixtures are provided under the MIT license.
