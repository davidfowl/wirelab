--------------------------- MODULE Refill ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES waiting, mature, draining, served, starts
vars == <<waiting, mature, draining, served, starts>>

(* One serialized room, three arrivals, staging capacities of two.
   Mature is a timer event per waiter. Finish represents a withdrawal
   only once a slot is free. No time, age election or shutdown proof. *)
Ids == 1..3
Init == /\ waiting = {} /\ mature = {} /\ draining = {}
        /\ served = {} /\ starts = 0
Accept == /\ Cardinality(waiting) < 2
          /\ \E i \in Ids \ (waiting \cup draining \cup served):
                waiting' = waiting \cup {i}
          /\ UNCHANGED <<mature, draining, served, starts>>
Age == /\ \E i \in waiting: mature' = mature \cup {i}
       /\ UNCHANGED <<waiting, draining, served, starts>>
Retire == /\ Cardinality(draining) < 2 \/ Mode = "overflow"
          /\ \E i \in waiting:
              /\ i \in mature \/ Mode = "early"
              /\ waiting' = IF Mode = "copy" THEN waiting ELSE waiting \ {i}
              /\ draining' = draining \cup {i}
              /\ starts' = starts + 1
          /\ UNCHANGED <<mature, served>>
Finish == /\ \E i \in draining:
               /\ draining' = draining \ {i}
               /\ served' = served \cup {i}
          /\ UNCHANGED <<waiting, mature, starts>>
Next == Accept \/ Age \/ Retire \/ Finish \/ UNCHANGED vars
Goal == /\ Cardinality(draining) <= 2
        /\ draining \cup served \subseteq mature
        /\ waiting \cap (draining \cup served) = {}
        /\ starts = Cardinality(draining) + Cardinality(served)
=====================================================================
