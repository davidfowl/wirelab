# Recording server checks

[Open the dashboard](https://github.com/davidfowl/wirelab/tree/soak-history)
· [View the recorder](https://github.com/davidfowl/wirelab/actions/workflows/soak-dashboard.yml)
· [Review the release criteria](../../../docs/READINESS.md#production-exit-criteria)

## What changes after a run?

The [recorder workflow](../../../.github/workflows/soak-dashboard.yml) follows a completed
Nightly HTTP soak, Fast server and admission checks or Checks of the checks run
on WireLab main,
including a failure or cancellation. It also
checks at 05:23 UTC daily. Use **Run workflow** on **Record soak results** on
main to catch up or regenerate the report. None of these triggers starts a server.

The recorder reads the triggering run and the latest 50 runs per workflow on main.
It checks each attempt of completed fast pushes, scheduled soaks and manual runs.
A single writer pushes a normal fast-forward to the separate
`soak-history` branch. The first publish creates that branch with
no source history. Recording needs Actions read and repository contents
write permission. The reporting code comes from main. The input ZIP
must match the GitHub digest and contain only a bounded CSV.
Only expected metadata and numeric samples enter the ledger.

* [Fast history](https://github.com/davidfowl/wirelab/blob/soak-history/checks.csv)
  has a row for each expected check on each attempt. The files in `checks/`
  preserve the job ID, times and step outcomes from the Actions API.
  No build logs or additional server executions are needed.
* The files in `controls/` preserve the result and time of each part of the
  [scheduled controls](../../../docs/guide.md#controls-every-night). A part with
  no job is missing, which is not a pass.
* `runs/<run>-<attempt>.json` preserves the tested revision, start time,
  profile, job and artifact IDs, digests, reasons, measurements and verdicts.
  Each attempt gets its own file. Existing records stay untouched on replay.
* `history.csv` has one row per server per attempt. Times are UTC.
  The job column holds the GitHub conclusion. The traffic column holds
  the workload step conclusion. See the JSON for the exact GitHub IDs.
* `README.md` and the two SVGs show the latest result and up to 30 attempts
  ordered by start time. The recorder job summary links to the same data.

The latest recovery table sums checked replies from the recorded
`served` values for that attempt. A missing or unreviewed sample has
no total. A failed run can still have successful replies. The verdict
includes the other limits and shutdown.

Check the timestamp against the [soak runs](https://github.com/davidfowl/wirelab/actions/workflows/nightly-soak.yml).
The combined dashboard requires at least one recorded soak. A recorder
failure leaves the previous dashboard in place. Retry before
the original artifacts expire in 14 days. The catch-up window is bounded.
An attempt with missing samples stays incomplete even if a later retry
passes. Inspect the linked jobs for the cause, including jobs omitted by a
partial rerun. A green recorder means publication worked. Check the soak
verdict itself.

## How to read fast checks

[Fast CI](../../../docs/guide.md#fast-checks-on-main) selects only the
affected checks. The panel shows the latest attempt alongside each check's
last success or failure and its own revision. A skipped check can leave an
earlier failure visible. A missing job, renamed step or duplicate match gives
no verdict. A missing observation stays in that attempt. A later run
can provide fresh evidence. Update the [step mapping](fast.py) when renaming a check.
Times are elapsed seconds from GitHub timestamps. Job time includes setup
and cache handling. It excludes queue time and can exceed the sum of step times.

Rattle uses rustc compatibility here. Lean and TLC concern shared admission
models. A green workflow does not qualify a native release or close a gate.
The [fast workflow history](https://github.com/davidfowl/wirelab/actions/workflows/fast-checks.yml)
can include runs newer than the last successful dashboard publication.

## How to read a soak change

A pass needs both successful job and traffic outcomes and 20 ordered periods.
[The importer](record.py) checks the limits from [the workload](../run.py)
again where the CSV permits. Only the traffic job sees unrounded latency
and clean shutdown. Since [#397](https://github.com/davidfowl/wirelab/issues/397)
the job checks all 20 steady clients in every period. Since
[#465](https://github.com/davidfowl/wirelab/issues/465) the importer can
check the count and minimum from the CSV too. A missing result and a
reported zero both fail. A complete sample with a missed limit or failed
traffic step is a failure. Missing, partial, corrupt or unrecognized evidence
cannot earn a pass. Charts leave a gap for incomplete attempts.

The baseline profile uses Ubuntu 24.04, SDK 11.0.101, Blood 0.0.19 and
20 periods of 30 seconds. The recorder hashes the Git tree entries for the
workflow, setup script, adapters and driver. Review changes to these files
and their budgets before updating `REVIEWED`. The offline check stops
publication on unreviewed changes. Keep old records with their own profile.
Use the tested SHA for server source and job logs for binary hashes.

Compare a server with its previous pass on the same profile. A failure
after a pass calls for investigation. Reproduce it on matched hardware
with client scheduling measured separately. Rate divides the served count
by 600 nominal seconds, excluding recovery pauses. A period can overrun.
Worst p99 is the maximum of 20 small GET percentiles. RSS growth uses the two half-run maxima after clients leave.
C# forces collection. A small sustained leak can still fit the 10% limit.

### How much CPU did each process use?

The dashboard sums elapsed, server CPU and driver CPU time across the
20 active periods. Each interval includes completion of outstanding
requests. Recovery, the separate RSS checks and explicit C# collection
are outside it. CPU includes all threads, so a process can use more
CPU seconds than elapsed seconds. No CPU target is implied.

The last four columns in `history.csv` give those three totals in
nanoseconds and the smallest checked reply count for any steady client
in any period. A missing client count leaves the minimum blank. The
per-attempt JSON retains each period, including RSS before settling.
That reading, the quiet reading and VmHWM all count against the same
peak limit. We leave the new columns blank on historical rows.

### Can a pass hide an early increase?

Yes. In a [local native Rattle run](https://github.com/davidfowl/wirelab/blob/5104d581/bench/soak/rattle/worker_recovery/fixed_length/longer/samples.csv)
quiet RSS rose from 3,884 KiB to 5,032 KiB in three rounds (+29.6%).
Across all twelve rounds the first half peaked at 5,152 KiB and the second
at 5,280 KiB (+2.5%). The larger baseline hides the initial increase.
That observation alone cannot establish a leak.

The dashboard shows both comparisons for the latest hosted attempt. Expand
the table below **Recent soak attempts** for earlier results. Early growth
compares the first quiet RSS with the larger of the next two readings. The
flag uses integer KiB before rounding, so a value displayed as +10.00%
can exceed 10%. Only the recorded half-to-half comparison affects the
growth verdict. Incomplete attempts or missing early readings show
**Unavailable**. Rendering leaves the stored samples and verdicts intact.

The [release table](gates.md) is maintained alongside the
[checklist](../../../docs/READINESS.md). For each criterion, link to a recorded
run or revision, keep the scope and misses visible and name the work
still needed on a release candidate. Update it when reviewers change
a deployment decision. A passing job cannot change any release decision.
CPU, allocations, descriptors, individual connection progress and native
Rattle still need evidence under [#9](https://github.com/davidfowl/wirelab/issues/9).

## Reproduce without traffic

Run from the repository root with a clean checkout of the history branch
beside the source. Rendering writes only the five derived files there.

```sh
python3 -B -m unittest bench.soak.test_nightly bench.soak.dashboard.test_record bench.soak.dashboard.test_chart bench.soak.dashboard.test_fast bench.soak.dashboard.test_controls
git worktree add --detach ../soak-report origin/soak-history
python3 -B -m bench.soak.dashboard ../soak-report
git -C ../soak-report diff --exit-code
```

Use the main revision that generated the report for an exact replay.
Tests change individual limits, corrupt records, interrupt a job and
rerun a failure. They use saved or synthetic inputs. They cannot measure
production traffic or prove that a scheduled event was delivered.
