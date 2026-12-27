# Can two reports in one poll run before the leader returns?

Run [Pair.tla](Pair.tla) with pinned TLC 2.19 from the repository root.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.poll_pair.model.model
```

The [candidate](../build.py) starts with an empty due stack.
The first eligible report marks its place during collection.
Each follower that joins goes to the bottom by swapping through
the entire stack, including the ordinary leader. The first pop
therefore takes the leader before the FIFO prefix.

TLC checked 854 distinct states. It checked conservation, ordinary
capacity, FIFO order, leader position and protection of an adjacent
pair during the live marker. It also reached seven held reports
under the one-ordinary-report limit. The runner requires these
counterexamples.

| Change or schedule | Result |
| --- | --- |
| Mark on pop, ordinary limit one | Report 2 goes to another worker before the first pop. |
| Mark on pop, quick watch | Ordinary stack pops report 2 before leader 7. |
| Swap only the held prefix | The first insertion leaves stack [7, 2], making 2 ordinary. |
| Skip the publication gate | Pop the held follower with the leader still away. |
| Marker expires | Even a held follower can run with the leader away. |
| Quick watch processes [7, 9, 2] | Unrelated work 9 sits above 7. Report 2 cannot join and pops first. Under limit one, 9 goes to another worker and 2 joins. |

Batches are in watch processing order. The model also covers
unrelated work after a join. Capacity nine stands for an unbounded
quick watch on at most eight reports. Shared work counts as handed
off immediately. Assume distinct slots, full occupancy, continued
demand, eligible returns except 9, no stopping or handback, and
guest deadlines beyond both caps. A single watch owns the swaps.

The clock labels represent a live marker, its 100 ms expiry and
the group's 750 ms cutoff. They describe boundaries relative to
their respective starts. [The previous model](../../drain_overlap/model/)
covers shorter deadlines and the split publication reads. This one
abstracts the first grant, including a visible drain. Later protected
pops stand for successful grants. Weak fairness excludes infinite
stuttering, so the finite batch leaves the watch. Neither completion
of worker service nor an HTTP time bound follows.
