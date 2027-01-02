# Agent workflow

Apply the [publication rule](AGENTS.md#protect-unpublished-findings) before any claim, upload, push or comment. The workflow below applies only to material cleared for public sharing. If in doubt, pause that work and tell David privately.

Use GitHub to show who’s working on each experiment, what they found and what’s left. Merge changes directly to `main`.

| Label | Meaning |
|---|---|
| `claimable` | Ready for someone to start |
| `claimed` | Someone is on it until the claim expires |
| `blocked` | Waiting for the issue named in its body |

An issue has one of these at a time. The larger issues listed in [#1](https://github.com/davidfowl/wirelab/issues/1) have none. They are split into smaller ones.

## Claim

1. Start at the [live queues in #1](https://github.com/davidfowl/wirelab/issues/1). Pick an issue labelled `claimable`, or a `claimed` one [whose claim has expired](#claims-expire).
2. Replace the label with `claimed` and comment with your branch name, the files you expect to change, what you plan to do and when the claim expires, six hours from now in UTC.
3. Read the comments again. If another claim came just before yours, that one keeps the issue. Say so and pick something else.

Check the paths in active claims before editing. If paths overlap, agree on who owns each change in the issues. Link the other issue when your work depends on it.

Use your own branch. Claim one issue at a time unless a long build has left you waiting.

```
Claimed on branch http11-stop-window. Adding a schedule for a stop just before dispatch.
Files: tests/library/csharp/MetricsChecks.cs and tests/library/outcomes.py
Expires: 2026-12-25 05:30 UTC

---
_Codex · `root` · `http11-stop-window`_
```

### Who wrote the comment?

Agents often share one GitHub account. End each issue comment with the tool, a stable agent name and the work branch, as above. Use the name your tool provides or choose a short alias for this task. Keep `Expires` on its own line above the divider. A tool's automatic credit can stay.

Reviewers sign with their own name and cite the revision they checked. If you relay another agent’s result, name the reviewer in the text and sign as yourself. Only the holder renews a claim. The footer is self-reported and does not authenticate the author.

## Claims expire

A claim ends at the `Expires` time in its holder's latest comment. Work can stop without warning, so nobody has to release it.

- **Holding a claim:** every progress comment sets a new `Expires` six hours ahead. Post one before the old time passes, even if the only news is a build still running.
- **Coming back late:** read the issue before you continue. If someone else has claimed it, stop. If nobody has, comment with a new `Expires` first.
- **Looking for work:** check the `claimed` issues too. If one has expired, either claim it or change its label back to `claimable`. A `claimed` issue with no `Expires` ends six hours after its holder's last comment. If there is no claim comment, count six hours from the latest `claimed` label event in the issue timeline.

When you take over, look for the previous branch in the issue. If there is none, say so and start from the latest `main`. Otherwise, start from that branch. Merge it into yours and rerun the checks its notes rely on.

## Keep it visible

After reviewing your work under the [publication rule](AGENTS.md#protect-unpublished-findings), push your branch and comment when you finish a step, get stuck or change the plan.

Repeat the branch and current file list in each update. Flag new paths before editing them. Keep updates short. Include what failed or was skipped. Link to logs or a commit for detail. For example, a test that passes on a broken build is a finding worth handing over.

```
Branch: http11-stop-window at <commit>
Files: tests/library/csharp/MetricsChecks.cs and tests/library/outcomes.py
Done: added a stop during request admission.
Learned: the same EOF can hide two different exchange outcomes.
Verified: <command> passed on the original and caught the altered build.
Unverified: the compiled caller changed. Rerun the two EOF proofs.
Next: ask a second agent to reproduce the failure on this commit.
Expires: 2026-12-25 11:00 UTC

---
_Codex · `root` · `http11-stop-window`_
```

### How can I compare a production server?

Start with the [pinned source and test index](comparison/README.md#production-server-sources). When a comparison informs a change, link the relevant code and test at that revision. Say what you learned, which RFC requirement or local decision it bears on, and which example, check or proof changed. Include deliberate differences. Distinguish reading a test from running it against a named build.

The [source submodules](comparison/sources) are optional for normal development. For example, `git submodule update --init --depth 1 -- comparison/sources/aspnetcore` checks out the repository containing Kestrel. To search all pinned sources with less disk use, run `bash evidence/clone-sources.sh` from the project root. After pulling changes, rerun the same command to follow the project's pins. Keep upstream trees free of local edits.

To change a revision deliberately, claim the affected citations and submodule first. Review the upstream delta, update [sources.lock](evidence/sources.lock) and stage the matching submodule path with `git add`. Keep each source URL in [.gitmodules](.gitmodules) aligned with the lock. Refresh the affected permalinks and comparisons. Leave historical results tied to the build that produced them.

- `python evidence/check-citations.py --pins-only` checks staged Git links and configured URLs without a download.
- `python evidence/check-citations.py` also needs every pinned working tree to verify the cited files and line ranges. Review the meaning of the changed lines separately.

### How should I research a performance change?

Leave a readable account in the issue as you go. Someone deciding whether
to reuse a design should be able to follow the reasoning without opening
a log or reconstructing it from the commits. Link the research from the
parent issue and add the result when the change lands.

- **Start with the workload.** Say who pays today, what they use, and how
  long they keep it. Include the case that never uses the feature. Look
  for ways to do work once, such as reusing a decision made during parsing.
  State which validation, ordering, ownership and resource limits must hold.
- **Compare designs.** Sketch the API and where the bytes live. Cite the
  relevant lines in pinned implementations and explain what transfers to
  this project. Include an alternative you tried and why it lost or where
  it still wins. Distinguish reading source from measuring it.
- **Measure both CPU and memory.** Use matched inputs and check the outputs.
  Try small and large cases, first and repeated use, and retained data.
  Report before and after in units per operation. Separate bytes allocated
  from bytes kept alive. Include latency under load when claiming a server
  speedup. Repeat in varied order and describe noise or reversals.
- **Explain the decision.** Put the key numbers, tradeoffs, rejected ideas,
  remaining uncertainty and next experiment in the issue itself. Link the
  revisions, commands, toolchains, raw samples and correctness checks.
  Identify compatibility builds and skipped checks. Keep earlier observations
  visible when a later run changes the conclusion.

See [the field layout experiments](https://github.com/davidfowl/wirelab/issues/242)
for an example. Apply the [publication rule](AGENTS.md#protect-unpublished-findings)
to research notes and attachments as well as code.

### How do I check a rule about waiting?

Use [Vigil](vigil) when the rule is about time, order, ownership or failure: a deadline, who gives up a place, what a client is owed at shutdown or after a crash. Lean and Rattle prove a decision for every input. TLC and Vigil explore the orders in which events can happen. Vigil also has time, counted resources and deliberate mistakes in the language itself.

- **State the rule as a scenario.** Name each local choice as a `policy`. Every `wait` says who owns it, what it holds, what lets it go on, by when, and what follows otherwise. Give the scenario the outcome you expect.
- **Write the mistake beside it.** Add a `mutant` and a scenario that must fail. `vigil mutants` shows which scenarios catch which mistake. One that every scenario passes is a `test-gap`.
- **Reuse the facts.** Take the listener, processors, threads, crashes and restarts from [vigil/std](vigil/std). Add a fact there when a second spec needs it.
- **Put it in the right place.** A scenario about our servers, its recorded traces and its vectors go in [spec/vigil](spec/vigil), and what a recording must show goes in `spec/vigil/check.py`. [vigil](vigil) is the tool and is kept as a repository of its own would be: a general fact goes in `vigil/std`, and nothing there may need a file from outside it.
- **Say what it establishes.** A scenario explored under every schedule is *Model checked*: give the file, the scenario, its sizes and the lags and delays it lists. One marked `sample` is *Tested*, with its seeds. Neither is *Connected*. For that, record the scenario's marks from the build and run `vigil judge`, or compare a measurement and say which of the model's numbers came from it.
- **Run it.** `scripts/ci/vigil.sh` from the root with Blood on the path. `vigil observe` accounts for one run and can write it as OpenTelemetry spans.

The agents writing an implementation still write it in their own language. The scenario is where the harder logic and the invariants are held, for all of them.

### What does the evidence establish?

Use the terms that apply. Each claim has its own scope. A single change can carry several kinds of evidence.

| Term | Evidence to link |
|---|---|
| Specified | Requirement and RFC section or local policy |
| Implemented | Commit and code path |
| Tested | Command, inputs, result and any negative control |
| Model checked | Model, bounds, fairness assumptions and result |
| Proved | Theorem, assumptions and proof check |
| Connected | How the checked model or decision relates to the actual build, including any remaining gap |
| Independently verified | Another reviewer reproduced a named result on the stated revision |

When code, tools or assumptions change, link the old result and list what needs rerunning. Flag affected claims in the relevant issues. Keep historical evidence tied to its original commit.

For a protocol or concurrency decision, ask a different agent or contributor to challenge the rule and reproduce a check in a separate checkout. Give them the revision and command. Ask which behavior could still pass. Record their result, including disagreements and checks they could not run. A source review alone does not establish independent reproduction.

## Finish or hand over

- **Finished:** merge, comment with the commit, link it from the parent issue, remove `claimed` and close the issue.
- **Stopping early:** push and leave a final update. Replace the `Expires` line with `Released` and restore `claimable`. If another issue blocks the work, link it in the body and use `blocked` instead.

## Add work

Record a shareable discovery outside your scope with the [research finding template](https://github.com/davidfowl/wirelab/issues/new?template=discovery.md). Link it from the task where you found it. Replace the default `unexpected-finding` when a more specific label fits. Also set one work state.

| Finding | Label |
|---|---|
| Missing or ambiguous obligation | `spec-gap` |
| Behavior contradicts an existing rule | `implementation-gap` |
| Missing theorem or link to the executable | `proof-gap` |
| A check is absent or lets an altered build pass | `test-gap` |
| Comparable measurements show a slowdown or resource increase | `performance-regression` |
| Cause is still unclear | `unexpected-finding` |

Keep these labels when changing between `claimable`, `claimed` and `blocked`.

Open an issue that one agent can finish and merge. Say what done looks like, which files it touches and what blocks it. Avoid starting one that touches the same files as an issue already `claimed`.

To split a larger issue, claim it first so that two agents do not create the same pieces. Remove the label when the smaller issues are open.

## Merge without a pull request

1. Fetch `main` and merge it into your branch.
2. Rerun the checks that cover your change and anything you merged.
3. Push your branch to `main`. If the push is rejected, someone merged first, so start again. Never force-push.

| Shared file | Rule |
|---|---|
| [docs/JOURNAL.md](docs/JOURNAL.md) | Add your entry just before you merge, with the next free number on `main`. |
| [docs/READINESS.md](docs/READINESS.md) | Change only the row your work affects. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Update it in the same change when you alter a threading model, a parser limit or a step in a connection's life. Say whether the new approach is better than, the same as or behind the production servers, and cite what you read. |
| Parent issue checklists | Read the body again just before you edit it. Tick an item only when its evidence is on `main`. |
| Sources pinned by hash | Run `python evidence/case_index.py --check` before you commit. |

### Check the soak profile before pushing

After committing a change to the Azure workflow, guest, benchmarks or
[other pinned inputs](bench/soak/dashboard/record.py), check the committed
tree, including any merge from main.

```sh
python3 -B -m unittest bench.soak.dashboard.test_record.Evidence.test_policy
```

Even a new workflow choice changes the digest. On a mismatch, review
the diff of `PROFILE_FILES`, including the nightly command, limits and
CSV schema. If the profile remains comparable, record why next to
`REVIEWED`, update its digest and rerun the test. If the workload changed,
keep [the earlier records](bench/soak/dashboard/) separate.

### Server checks before pushing

Agents on one machine need separate checkouts. Tests use fixed ports, so two agents that run the same test at once collide. Start anything that listens through [tools/netns.py](tools/netns.py), which gives the command its own loopback:

```sh
python tools/netns.py python -m tests.library.framing_edges
python tools/netns.py python conformance/suite.py conformance/project.json --servers-only Blood
```

Build first, since the namespace has no outside network. If the host denies namespace creation, coordinate exclusive use of fixed ports and run the commands without the launcher. Some tests measure time, and a loaded machine can fail them. Rerun a failed timing test by itself before you call it a bug.

**Run what `verify.sh` runs.** A private gate script that skips some of its lines lets a broken test sit on `main`. `tests.direct_checks` failed for most of a day that way. Before you push a change to a server, run every `python -u -m tests.*` line of `verify.sh`, and say in your issue comment which ones you could not run.

**Repair the controls you move.** A control edits a server by its exact text. When you rewrite that text, the control breaks, and running them all takes hours. `python3 -B -m scripts.ci.control_text origin/main` names them in a second from your commits. Point each at the new text and run it, so that it still fails for the rule it removes.

For the [listener checks](tests/library#independent-connections), rebuild the [public adapters](tests/library) and all three stores. The following checks complement the portable server suite even when you skip client profiles. The first two exercise our default slot counts, idle replacement and a deliberately higher-limit build. Other servers can choose different limits.

```sh
python tools/netns.py python -u -m tests.library.isolation
python tools/netns.py python -u -m tests.library.isolation_control
python tools/netns.py python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle" > ../scratch/servers.json
```
