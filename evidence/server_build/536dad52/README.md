[Release builds](../) / [Verification #11](https://github.com/davidfowl/wirelab/issues/11)

# Server RC7

**Hold.** The verification target is
[536dad52d22bb6bd1b479d26f1bbce5f33a8fa2f](https://github.com/davidfowl/wirelab/tree/536dad52d22bb6bd1b479d26f1bbce5f33a8fa2f).
[Attempt 1](https://github.com/davidfowl/wirelab/actions/runs/52887059924)
started on 31 December 2026 with `keep_going=false`. No pass is
recorded here. All three strict parts must pass before paired builds.
An uninterrupted clean-host run remains separate.

## Why another candidate?

The [RC6 libraries](../1b9c934e/outcomes/) could count exchanges, but
their load applications never reported those counts. RC7 changes the
three load applications and the checks around them. The server library
sources are unchanged. New release builds must pass the ordinary route
mix and [report exactly 14 completions](../#which-program-receives-the-mixed-traffic)
on both copies. The [local admission results](../../../bench/soak/origin/#did-the-origin-count-the-refusal)
cover one build per language.

## Which scripts should the reviewer expect?

The [splitter](../../../scripts/ci/verify_part.py) now distributes the
longest checks first. We generated these expected script digests from
the pinned checkout before dispatch. Counts exclude work repeated on
all three machines. Compare the downloaded scripts' recorded hashes
and checkout identities using the [strict log reader](../strict.py).

| Part | Commands assigned only here | Expected script SHA-256 |
|---|---:|---|
| 1 | 44 | `f76c9a2106223d6d2880f89424cb4757133419d3c8e5f71031fa268a90806369` |
| 2 | 41 | `3d348db035731199841142c2af9b1700bf76ba7f62ca1db130373b6815555c14` |
| 3 | 45 | `4757cbaf977a109ec0c03607355507d57a1a8e2129994567467e4f2c96d7e9e2` |

## What can we compare with RC6?

The original [RC6 load archives](../1b9c934e/archives.csv) use 64 slots,
32 MiB of upload credit and 64 workers for Blood and native Rattle.
These match the proposed RC7 commands without `--outcomes`. Keep
counters off on both sides of a local version swap. A trial requiring
counter collection must reject RC6 before launch. RC6 remains held.
It has no approval as a production fallback.

Retain the [first C# waiter miss](../1b9c934e/#when-did-the-next-request-finish),
[Blood teardown issue](https://github.com/davidfowl/wirelab/issues/436)
and the [local Vigil timeout](https://github.com/davidfowl/wirelab/issues/10#issuecomment-8241880906).
The [release decisions](../../../docs/READINESS.md#production-exit-criteria)
still require candidate-specific review. No sustained qualification
or deployment took place.
