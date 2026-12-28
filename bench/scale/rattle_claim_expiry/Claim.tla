--------------------------- MODULE Claim ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES tick, worker, peer, tail, extra, lost
vars == <<tick, worker, peer, tail, extra, lost>>

(* #370. Start when one worker commits its successful final response
   with the first mature waiter held. One room, one full slot of
   interest and another eligible idle victim. No shutdown, other
   departures, routing or earlier drain. Fill probes the staging bound
   with inert followers. No follower can take this waiter's slot.
   A tick is 100 ms. A responsive keeper acts at expiry, another
   worker replies by the next tick. Return may occur first, tie with
   expiry or never occur. No guarantee of real scheduler progress. *)
Init == /\ tick = 0 /\ worker = "claimed" /\ peer = "held"
        /\ tail = 0 /\ extra = FALSE /\ lost = FALSE

Charge == IF worker = "detached" THEN 1 ELSE 0
Pending == tail + (IF peer = "held" THEN 1 ELSE 0)

Fill == /\ Pending + (IF Mode = "overbook" THEN 0 ELSE Charge) < 16
        /\ tail' = tail + 1
        /\ UNCHANGED <<tick, worker, peer, extra, lost>>

Return == /\ worker \in {"claimed", "detached"}
          /\ worker' = "returned"
          /\ peer' = IF worker = "claimed" THEN "promoted" ELSE peer
          /\ lost' = (worker = "detached" /\ Mode = "stale")
          /\ UNCHANGED <<tick, tail, extra>>

Expire == /\ tick >= 1 /\ worker = "claimed"
          /\ IF Mode = "expiry"
                THEN /\ extra' = TRUE /\ UNCHANGED <<worker, peer>>
                ELSE /\ worker' = "detached" /\ peer' = "promoted"
                     /\ UNCHANGED extra
          /\ UNCHANGED <<tick, tail, lost>>

Serve == /\ peer = "promoted" /\ peer' = "served"
         /\ UNCHANGED <<tick, worker, tail, extra, lost>>

Clock == /\ tick < 10
         /\ (tick < 1 \/ worker # "claimed" \/ Mode = "stall")
         /\ (tick < 2 \/ peer = "served" \/ Mode = "stall")
         /\ tick' = tick + 1
         /\ UNCHANGED <<worker, peer, tail, extra, lost>>

Next == Fill \/ Return \/ Expire \/ Serve \/ Clock \/ UNCHANGED vars
Goal == /\ Pending + Charge <= 16
        /\ (worker = "claimed") = (peer = "held")
        /\ ~extra /\ ~lost
        /\ (tick = 10 => peer = "served")
====================================================================
