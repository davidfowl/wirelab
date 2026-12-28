--------------------------- MODULE Helper ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES hints, turn, armed, busy, slotRoom, workerId, finish
vars == <<hints, turn, armed, busy, slotRoom, workerId, finish>>

(* #374. One guest in room 1. Both local workers and the helper from
   room 0 have hints for the same seat at turn 0. This deliberately
   allows overlapping readiness notifications. Take and Finish each
   have a single room-lock boundary. Finish abstracts I/O, the claim
   protocol and the owner's selection of a replacement. No wrap,
   shutdown, unrelated vacancy, progress or fairness assumption. *)
Workers == {0, 1, 2}
Init == /\ hints = Workers /\ turn = 0 /\ armed = TRUE
        /\ busy = {} /\ slotRoom = 1 /\ workerId = 0 /\ finish = "none"

Valid == (armed /\ (turn = 0 \/ Mode = "stale"))
         \/ (Mode = "copy" /\ busy # {})

Hint(w) ==
    /\ w \in hints /\ hints' = hints \ {w}
    /\ IF Valid THEN
          /\ busy' = busy \cup {w}
          /\ armed' = FALSE
          /\ turn' = turn + 1
          /\ slotRoom' = IF w = 2 /\ Mode = "wrong" THEN 0 ELSE 1
          /\ workerId' = IF w = 2 /\ Mode = "alias" THEN 1 ELSE w
       ELSE UNCHANGED <<busy, armed, turn, slotRoom, workerId>>
    /\ UNCHANGED finish

(* Owner either re-seats this peer, leaves its place vacant, or seats
   a freshly promoted waiter. The helper never chains service of the promoted peer. *)
Finish ==
    /\ busy # {}
    /\ finish' \in {"sit", "leave", "promote"}
    /\ armed' = (finish' # "leave")
    /\ busy' = {}
    /\ UNCHANGED <<hints, turn, slotRoom, workerId>>

Next == (\E w \in Workers: Hint(w)) \/ Finish \/ UNCHANGED vars
Goal == /\ Cardinality(busy) <= 1 /\ slotRoom = 1
        /\ (busy # {} => busy = {workerId} /\ ~armed)
        /\ (finish # "none" => busy = {} /\ (armed = (finish # "leave")))
        /\ turn = Cardinality(busy) + (IF finish # "none" THEN 1 ELSE 0)
====================================================================
