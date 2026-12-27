------------------------- MODULE Places -------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Spare, Fault
VARIABLES active, held, accepted, visited
vars == <<active, held, accepted, visited>>
Init == /\ active = {0,1} /\ held = active
        /\ accepted = FALSE /\ visited = FALSE
Finish == /\ \E i \in active: active' = active \ {i}
          /\ UNCHANGED <<held, accepted, visited>>
Release == /\ \E i \in held:
                  /\ (i \notin active \/ Fault = "early")
                  /\ held' = held \ {i}
           /\ UNCHANGED <<active, accepted, visited>>
Accept == /\ ~accepted /\ (Cardinality(held) < 2 + Spare \/ Fault = "over")
          /\ accepted' = TRUE /\ UNCHANGED <<active, held, visited>>
Visit == /\ ~visited /\ (accepted \/ Fault = "race")
         /\ visited' = TRUE /\ UNCHANGED <<active, held, accepted>>
Step == Finish \/ Release \/ Accept \/ Visit
Done == visited /\ held = {} /\ UNCHANGED vars
Spec == Init /\ [][Step \/ Done]_vars /\ WF_vars(Step)
Safe == /\ active \subseteq held
        /\ (visited => accepted)
        /\ Cardinality(held) + (IF accepted THEN 1 ELSE 0) <= 2 + Spare
Full == accepted => Cardinality(active) < 2
Progress == <>visited
==================================================================
