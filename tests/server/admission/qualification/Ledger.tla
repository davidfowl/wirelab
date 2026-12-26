---------------------------- MODULE Ledger ----------------------------
EXTENDS Integers, FiniteSets

CONSTANT Fault
VARIABLES live, queued, free
vars == <<live, queued, free>>

Original == {"A", "B", "C", "D"}
Waiting == {"Cq", "Dq"}
Cost(x) == IF x \in Waiting THEN 3 ELSE 2
Host(x) == IF x = "Cq" THEN "C" ELSE "D"

Init == /\ live = Original
        /\ queued = Waiting
        /\ free = 0

\* Only the terminal refund changes the ledger. A has stopped and joined,
\* C aborted, B and D finished, or a successor completed.
Release(x) ==
    /\ x \in live
    /\ live' = live \ {x}
    /\ free' = free + CASE x = "C" /\ Fault = "double" -> 4
                        [] x = "C" /\ Fault = "leak" -> 0
                        [] OTHER -> Cost(x)
    /\ UNCHANGED queued

\* A successful reservation is one atomic decision on current credit.
\* No dispatch or refusal policy is modeled when a grant cannot fit.
Grant(x) ==
    /\ x \in queued
    /\ Host(x) \notin live \/ Fault = "parallel"
    /\ Cost(x) <= free \/ Fault = "early"
    /\ queued' = queued \ {x}
    /\ live' = live \cup {x}
    /\ free' = free - Cost(x)

Done == live = {} /\ queued = {}
Work == (\E x \in live : Release(x)) \/ (\E x \in queued : Grant(x))
Next == Work \/ (Done /\ UNCHANGED vars)
Base == Init /\ [][Next]_vars
Spec == Base /\ WF_vars(Work)

\* Compute charges independently from the set of active owners.
Held == 2 * Cardinality(live \cap Original) + 3 * Cardinality(live \cap Waiting)
Bound == Held <= 8
Accounting == free + Held = 8
Serial == \A x \in live \cap Waiting : Host(x) \notin live
Recovery == <>(Done /\ free = 8)
=======================================================================
