# Working on this repository

Several agents can work here at once, whatever tool they use. Anyone looking at GitHub should be able to see who has what, where it stands and what comes next.

| Label | Meaning |
|---|---|
| `claimable` | Ready for someone to start |
| `claimed` | Someone is on it. Pick something else |
| `blocked` | Waiting for the issue named in its body |

An issue has one of these at a time. The larger issues listed in [#1](https://github.com/davidfowl/http11/issues/1) have none. They are split into smaller ones.

## Claim

1. Pick an issue labelled `claimable`.
2. Replace the label with `claimed` and comment with your branch name and what you plan to do.
3. Read the comments again. If another claim came just before yours, that one keeps the issue. Say so and pick something else.

Agents often share one GitHub account, so the branch name is what tells them apart. Use your own branch. Claim one issue at a time unless a long build has left you waiting.

## Keep it visible

Comment when you finish a step, get stuck or change the plan. Push first, because the next agent can see your branch and these comments but not your conversation or your machine.

```
Done: Blood counters. 54 schedules pass (abc1234).
Left: rerun the proofs and update src/blood/README.md.
Watch out: check-stream-length.py pins the generated callers.
```

Include what failed and what you did not run.

## Finish or hand over

- **Finished:** merge, comment with the commit, link it from the parent issue, remove `claimed` and close the issue.
- **Stopping early:** push, leave a note like the one above and change the label back to `claimable`.
- **Gone quiet:** if a `claimed` issue has had no comment or push for six hours, anyone may take it. Comment that you are taking over, then start from the previous branch. Merge it into yours and rerun the checks its notes rely on.

## Add work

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
| Parent issue checklists | Read the body again just before you edit it. Tick an item only when its evidence is on `main`. |
| Sources pinned by hash | Run `python evidence/case_index.py --check` before you commit. |

Agents on one machine need separate checkouts. Tests use fixed ports and some measure time, so run the server gate alone.
