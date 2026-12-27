---------------------------- MODULE Slots ----------------------------
CONSTANTS Modes, External
VARIABLES mode, jobs, probe, released
vars == <<mode, jobs, probe, released>>
Pair == {1, 2}

\* Both handlers start on pool workers. A dedicated slot, if used,
\* has the same index as the handler but is outside the pool.
Init == /\ mode \in Modes
        /\ jobs = [i \in Pair |-> "pool"]
        /\ probe = "idle" /\ released = FALSE

Park(i) ==
    /\ jobs[i] = "pool"
    /\ jobs' = [jobs EXCEPT ![i] = CASE mode = "sync" -> "blocked"
                                      [] mode = "async" -> "awaiting"
                                      [] mode = "dedicated" -> "offloaded"]
    /\ UNCHANGED <<mode, probe, released>>

Ready ==
    /\ probe = "idle" /\ (\A i \in Pair : jobs[i] # "pool")
    /\ probe' = "pending"
    /\ UNCHANGED <<mode, jobs, released>>

Read ==
    /\ probe = "pending"
    /\ \E i \in Pair : jobs[i] \notin {"pool", "blocked"}
    /\ probe' = "read"
    /\ UNCHANGED <<mode, jobs, released>>

\* A separate controller needs neither a worker nor a completed read.
Release ==
    /\ External /\ probe # "idle" /\ ~released
    /\ released' = TRUE
    /\ UNCHANGED <<mode, jobs, probe>>

Finish(i) ==
    /\ released /\ jobs[i] # "done"
    /\ jobs' = [jobs EXCEPT ![i] = "done"]
    /\ UNCHANGED <<mode, probe, released>>

Complete == probe = "read" /\ (~External \/ (\A i \in Pair : jobs[i] = "done"))
Work == Ready \/ Read \/ Release \/ (\E i \in Pair : Park(i) \/ Finish(i))
Next == Work \/ (Complete /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Progress == <>Complete
NoSpare == (mode = "sync" /\ ~released) => probe # "read"
======================================================================
