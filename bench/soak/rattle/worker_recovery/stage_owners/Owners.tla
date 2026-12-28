--------------------------- MODULE Owners ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
Workers == {1, 2}
VARIABLES pos, upper, peak, lower
vars == <<pos, upper, peak, lower>>

(* One successful fixed body per worker. Actions bracket reserve and
   drop. A delayed fetch_max uses the saved fetch_add result and must
   complete before the reply. Its final value is the same as folding
   the maximum at entry. No reset while a wave is active. *)
Count(p, lo, hi) == Cardinality({i \in Workers : p[i] >= lo /\ p[i] <= hi})
Max(a, b) == IF a >= b THEN a ELSE b
Init == /\ pos = [i \in Workers |-> 0]
        /\ upper = 0 /\ peak = 0 /\ lower = 0
Step(i) ==
    /\ pos[i] < 6
    /\ pos' = [pos EXCEPT ![i] = @ + 1]
    /\ upper' = IF Fault = "last" THEN Count(pos', 1, 5)
                 ELSE Max(upper, Count(pos', 1, 5))
    /\ peak' = Max(peak, Count(pos', 2, 4))
    /\ lower' = IF Fault = "credit" THEN 2 ELSE Max(lower, Count(pos', 3, 3))
Done == \A i \in Workers : pos[i] = 6
Next == (\E i \in Workers : Step(i)) \/ (Done /\ UNCHANGED vars)
Bounds == Done => (1 <= lower /\ lower <= peak /\ peak <= upper /\ upper <= 2)
=====================================================================
