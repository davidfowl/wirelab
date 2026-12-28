---------------------------- MODULE Route ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES held, retired, busy
vars == <<held, retired, busy>>

(* One waiting connection, two rooms, stable oldest in room 1. One
   successful locked transfer is atomic. Failed attempts can retry.
   No fairness or clock claim. *)
Init == /\ held = {2} /\ retired = 0 /\ busy \in BOOLEAN
Free == /\ busy /\ busy' = FALSE /\ UNCHANGED <<held, retired>>
Move == /\ held = {2} /\ ~busy /\ Mode # "local"
        /\ held' = IF Mode = "copy" THEN {1, 2} ELSE {1}
        /\ UNCHANGED <<retired, busy>>
Finish == /\ ~busy /\ held # {}
          /\ \E room \in held: /\ room = 1 \/ Mode = "local"
                               /\ retired' = room
                               /\ held' = held \ {room}
          /\ UNCHANGED busy
Next == Free \/ Move \/ Finish \/ UNCHANGED vars
Goal == /\ Cardinality(held) + (IF retired = 0 THEN 0 ELSE 1) = 1
        /\ retired # 2
=====================================================================
