-------------------------- MODULE Admission --------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, free, seen
vars == <<phase, free, seen>>
Capacity == 4
Cost == <<2, 3, 2>>
Peers == DOMAIN Cost

Init == /\ phase = [p \in Peers |-> "ready"]
        /\ free = Capacity
        /\ seen = [p \in Peers |-> 0]

Observe(p) ==
    /\ phase[p] = "ready"
    /\ seen' = [seen EXCEPT ![p] = free]
    /\ phase' = [phase EXCEPT ![p] = "pending"]
    /\ UNCHANGED free

\* A real grant must use the current value at its atomic update.
Decide(p) ==
    LET available == IF Fault = "race" THEN seen[p] ELSE free
        fits == Cost[p] <= available
    IN /\ phase[p] = "pending"
       /\ phase' = [phase EXCEPT ![p] = IF fits THEN "reading" ELSE "done"]
       /\ free' = IF fits THEN available - Cost[p] ELSE free
       /\ UNCHANGED seen

Body(p) ==
    /\ phase[p] = "reading"
    /\ phase' = [phase EXCEPT ![p] = "writing"]
    /\ free' = IF Fault = "early" THEN free + Cost[p] ELSE free
    /\ UNCHANGED seen

\* Failure while reading and completion of output both end ownership.
Finish(p) ==
    /\ phase[p] \in {"reading", "writing"}
    /\ phase' = [phase EXCEPT ![p] = "done"]
    /\ free' = IF Fault = "leak" /\ phase[p] = "reading" THEN free ELSE free + Cost[p]
    /\ UNCHANGED seen

Work == \E p \in Peers : Observe(p) \/ Decide(p) \/ Body(p) \/ Finish(p)
Done == \A p \in Peers : phase[p] = "done"
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Held(p) == IF phase[p] \in {"reading", "writing"} THEN Cost[p] ELSE 0
Total == Held(1) + Held(2) + Held(3)
Bound == Total <= Capacity
Accounting == free + Total = Capacity
Completion == <>Done
=====================================================================
