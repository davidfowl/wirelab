----------------------------- MODULE Window -----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
Workers == 1..2
Unit == 8192
VARIABLES owners, resumed, length, window, eager, deferred, previous, saved, event
vector == <<length, eager, deferred>>
vars == <<owners, resumed, vector, window, previous, saved, event>>

\* Compare two versions on the same input. Start after an 8 KiB prefix.
Init == /\ owners = {1} /\ resumed = FALSE
        /\ length = Unit /\ eager = Unit /\ deferred = Unit /\ window = 2*Unit
        /\ previous = <<length, eager, deferred, window>> /\ saved = vector /\ event = "prefix"

\* One step_direct through truncate. The two capacities are lower bounds.
Grow(c) == IF c < length + window THEN length + window ELSE c
Direct ==
    /\ owners # {} /\ length < 3*Unit
    /\ event' \in IF resumed THEN {"skip","data"} ELSE {"skip","timeout","data"}
    /\ previous' = <<length, eager, deferred, window>> /\ eager' = Grow(eager)
    /\ deferred' = IF event' = "skip" THEN deferred ELSE Grow(deferred)
    /\ IF event' = "data"
       THEN /\ length' = length + Unit /\ window' = 2*Unit
            /\ UNCHANGED <<owners, saved>>
       ELSE /\ length' = length /\ owners' = {} /\ saved' = vector'
            /\ UNCHANGED window
    /\ UNCHANGED resumed

\* The slot transfers the saved vector to the next worker, at most once here.
Resume ==
    /\ owners = {} /\ ~resumed /\ resumed' = TRUE
    /\ \E i \in Workers : owners' = IF Fault = "copy" THEN Workers ELSE {i}
    /\ length' = saved[1] /\ eager' = saved[2]
    /\ deferred' = IF Fault = "shrink" THEN saved[1] ELSE saved[3]
    /\ window' = Unit /\ event' = "resume" /\ UNCHANGED <<saved,previous>>

Done == length = 3*Unit \/ (resumed /\ owners = {})
Step == Direct \/ Resume
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done
Exclusive == Cardinality(owners) <= 1
Transferred == event = "resume" => vector = saved
Ordered == length <= deferred /\ deferred <= eager
Skipped == event = "skip" => length = previous[1] /\ deferred = previous[3]
Attempted == event \in {"data","timeout"} =>
    /\ length = previous[1] + (IF event = "data" THEN Unit ELSE 0)
    /\ deferred >= previous[1] + previous[4]
\* Deliberately stronger claims.
EagerSkipped == event = "skip" => eager = previous[2]
NoBytesNoGrowth == event \in {"skip","timeout"} => deferred = previous[3]
SameOwner == event = "resume" => owners = {1}
=========================================================================
