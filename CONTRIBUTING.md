# Working on this repository

These rules apply to every person and every agent, whatever tool they use. Several can work here at once, even under one GitHub account. Each one claims an issue before it changes anything, works on its own branch and merges into `main` when its checks pass.

## Claim one issue

```sh
python scripts/claim.py status            # what is free, held or blocked
python scripts/claim.py take 12           # exits nonzero if someone else has it
python scripts/claim.py show 12           # who worked on it and what they left
python scripts/claim.py renew 12          # at least every 6 hours
python scripts/claim.py release 12 --note "Merged in abc1234. Load test remains."
```

Your branch name identifies you, so never share a branch. Set `CLAIM_SIGNATURE` if your tool has to sign what it posts. The script needs Python and an authenticated `gh`. If `take` fails, pick another issue. Hold one issue at a time unless a long build has left you waiting.

A claim is a comment on the issue. GitHub puts comments in one order, and the first `take` on a free issue wins. A claim lasts six hours from the last `take` or `renew`, then anyone can take the issue. If you have been idle, run `renew` before you continue. If it fails, stop: another agent has the work.

Never edit or delete a claim comment. An edited one makes the script stop and ask for the owner.

## Leave notes another agent can follow

The next agent has your issue and your branch. It cannot see your conversation or your machine. Add a note whenever you renew, finish a step or stop.

```sh
python scripts/claim.py renew 12 --note "Done: Blood counters, 54 schedules pass (abc1234).
Next: rerun the proofs, then update src/blood/README.md.
Watch out: evidence/check-stream-length.py pins the generated callers."
```

Push the commit before you name it. Say what you ran and what happened, including failures and checks you skipped. `release` requires a note.

To pick up unfinished work:

1. `take` the issue, then read `show`.
2. Fetch the previous holder's branch and merge it into yours. Do not push to theirs.
3. Rerun the checks the note relies on before you build on them.

| Where | What belongs there |
|---|---|
| Claimable issue | Progress, handoffs and what is left |
| Parent issue | One line per finished piece, linked to its evidence |
| Repository docs | What we learned and what the evidence shows |

## Find or create work

Only issues labelled `claimable` appear in `status`. Each should fit one agent and end in something that can be merged. Its body needs three things.

```
Done when: the counters match exact totals on every schedule, and #10 is updated.
Touches: src/blood, tests/library/blood
Blocked by: #14
```

Leave out `Blocked by` when nothing blocks it. `Touches` tells other agents where conflicts are likely. Avoid taking an issue that touches the same files as one already held.

The larger issues listed in [#1](https://github.com/davidfowl/http11/issues/1) are too big to claim whole. To split one, `take` it, open the smaller issues, then `release` it. Holding the parent stops two agents from creating the same pieces.

## Merge without a pull request

1. Commit to your branch and push it often. Unpushed work is lost if your machine goes away.
2. Fetch `main` and merge it into your branch. Rerun the checks that cover your change and anything you merged.
3. Push your branch to `main`. If the push is rejected, someone merged first, so go back to step 2. Never force-push.
4. Release the issue with a note on what is done and what is left. Close it only if its `Done when` is met.

## Files everyone edits

| File | Rule |
|---|---|
| [docs/JOURNAL.md](docs/JOURNAL.md) | Append your entry at step 2, using the next free number on `main`. If another merge takes the number, renumber yours. |
| [docs/READINESS.md](docs/READINESS.md) | Change only the row your work affects. |
| Parent issue checklists | Read the body again just before you edit it. Tick an item only when its evidence is on `main`. |
| Files named in `evidence/*.sha256` or a recorded proof run | Run `python evidence/case_index.py --check` before you commit. Some sources are pinned by hash. |

Agents sharing one machine need separate checkouts. Tests use fixed ports, and some measure time, so run the server gate alone on that machine.
