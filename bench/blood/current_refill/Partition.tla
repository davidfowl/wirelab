----------------------------- MODULE Partition -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES confirmed, chosen
vars == <<confirmed, chosen>>
\* One stable waiter, two full watches, one eligible representative each.
\* Watch 1 owns the globally oldest. A claim here is already atomic,
\* deliberately ruling out double retirement as an explanation.
Init == /\ confirmed = {} /\ chosen = 0
Confirm(w) == /\ w \notin confirmed
              /\ confirmed' = confirmed \cup {w}
              /\ UNCHANGED chosen
Decide(w) == /\ w \in confirmed
             /\ Mode = "local" \/ w = 1
             /\ chosen' = w
             /\ UNCHANGED confirmed
Next == \/ /\ chosen = 0
           /\ \E w \in {1, 2} : Confirm(w) \/ Decide(w)
        \/ /\ chosen # 0 /\ UNCHANGED vars
Goal == chosen \in {0, 1}
=============================================================================
