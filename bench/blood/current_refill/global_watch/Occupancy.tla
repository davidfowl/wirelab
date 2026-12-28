--------------------------- MODULE Occupancy ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES hole, count, phase, everFull, answer
vars == <<hole, count, phase, everFull, answer>>
Rooms == {1, 2}
Full(h) == h[1] = 0 /\ h[2] = 0

\* One slot per room. The observable stamp is zero iff there is a hole.
Init == /\ hole \in [Rooms -> {0,1}] /\ count = hole
        /\ phase = "first" /\ everFull = Full(hole) /\ answer = FALSE

Change(i) ==
    /\ phase # "done"
    /\ (i = 2 \/ phase = "first" \/ Mode = "unlock")
    /\ hole' = [hole EXCEPT ![i] = 1 - @]
    /\ count' = IF Mode = "skip" /\ hole[i] = 0 THEN count ELSE [count EXCEPT ![i] = hole'[i]]
    /\ everFull' = (everFull \/ Full(hole'))
    /\ UNCHANGED <<phase, answer>>

ReadA == /\ phase = "first"
         /\ phase' = IF count[1] = 0 THEN "second" ELSE "done"
         /\ UNCHANGED <<hole, count, everFull, answer>>
ReadB == /\ phase = "second" /\ phase' = "done"
         /\ answer' = (count[2] = 0)
         /\ UNCHANGED <<hole, count, everFull>>

Next == (\E i \in Rooms : Change(i)) \/ ReadA \/ ReadB \/ (phase = "done" /\ UNCHANGED vars)
\* Demand equality at the decision for the real implementation.
\* For each mutant seek even a positive with no full state at all.
Goal == phase # "done" \/ (IF Mode = "safe" THEN answer = Full(hole)
                              ELSE IF answer THEN everFull ELSE ~Full(hole))
============================================================================
