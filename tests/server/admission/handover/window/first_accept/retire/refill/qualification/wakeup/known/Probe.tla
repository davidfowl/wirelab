---------------------------- MODULE Probe ----------------------------
EXTENDS Naturals
CONSTANT Conflate
VARIABLES state, now, due, failedUntil, ready
vars == <<state, now, due, failedUntil, ready>>

\* Begin on an eligible full table, after a known empty observation.
\* The client arrives before the original two-tick timer.
Init == /\ state = "armed" /\ now = 0 /\ due = 2
        /\ failedUntil = 0 /\ ready = FALSE

Arrive == /\ ~ready /\ ready' = TRUE /\ UNCHANGED <<state, now, due, failedUntil>>
Hint == /\ state = "armed" /\ ready
        /\ state' = "inspect" /\ due' = now
        /\ UNCHANGED <<now, failedUntil, ready>>
Tick == /\ state = "timer" /\ now < due
        /\ now' = now + 1 /\ UNCHANGED <<state, due, failedUntil, ready>>
Inspect ==
    /\ ready /\ state \in {"timer", "inspect"} /\ due = now
    /\ \/ /\ state' = "notice" /\ UNCHANGED <<due, failedUntil>>
       \/ /\ state' = IF Conflate THEN "armed" ELSE "timer"
          /\ due' = now + 2 /\ failedUntil' = now + 2
    /\ UNCHANGED <<now, ready>>

End == state = "notice" \/ now = 5
Step == ~End /\ (Arrive \/ Hint \/ Inspect \/ Tick)
Original == Init /\ [][Step]_vars /\ WF_vars(Step)
Next == Step \/ (End /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Fallback == state = "inspect" => now >= failedUntil
Progress == <>End
Recovered == ~(state = "notice" /\ now = 4)
==========================================================================
