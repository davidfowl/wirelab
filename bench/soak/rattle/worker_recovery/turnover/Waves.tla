---------------------------- MODULE Waves ----------------------------
EXTENDS Naturals

VARIABLES n, initial, gated, taken, returned, idle, hits
params == <<n, initial, gated>>
vars == <<params, taken, returned, idle, hits>>
cap == 2
Min(x, y) == IF x < y THEN x ELSE y

\* All n requests already have grants. Checkouts and returns are atomic.
\* Every body is full and fits its vector. No other pool operations run.
Init == /\ n \in 1..8 /\ initial \in 0..cap /\ gated \in BOOLEAN
        /\ taken = 0 /\ returned = 0 /\ hits = 0 /\ idle = initial

Take == /\ taken < n
        /\ taken' = taken + 1
        /\ hits' = IF idle > 0 THEN hits + 1 ELSE hits
        /\ idle' = IF idle > 0 THEN idle - 1 ELSE idle
        /\ UNCHANGED <<params, returned>>

Give == /\ returned < taken
        /\ (~gated \/ taken = n)
        /\ returned' = returned + 1
        /\ idle' = Min(cap, idle + 1)
        /\ UNCHANGED <<params, taken, hits>>

Done == returned = n
Step == Take \/ Give
Next == Step \/ (Done /\ UNCHANGED vars)
Base == Init /\ [][Next]_vars
Spec == Base /\ WF_vars(Step)
Finish == <>Done

Accounting == /\ hits \in Min(initial, taken)..taken
              /\ ((initial = 0 /\ taken > 0) => hits < taken)
              /\ idle \in 0..cap
              /\ (Done => idle = Min(cap, initial + n - hits))
Overlap == gated => hits = Min(initial, taken)

\* Two checkouts can overlap while the third arrives after a return.
Three == Init /\ n = 3 /\ initial = 0 /\ ~gated
Example == Three /\ [][Next]_vars
GrantsImplyOverlap == Done => hits = Min(initial, n)
=======================================================================
