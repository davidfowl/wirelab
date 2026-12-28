--------------------------- MODULE Reserve ---------------------------
CONSTANT Mode
VARIABLES route, accept
vars == <<route, accept>>

(* One new listener event and one pending transfer to the last slot.
   route keeps the inside lock between Check and Publish. Announce
   increments accepting before the local worker tests the lock.
   Serve is permission to take this slot, even if accept later fails. *)
Init == /\ route = "looking" /\ accept = "asleep"
Check == /\ route = "looking" /\ accept = "asleep"
         /\ route' = "locked" /\ UNCHANGED accept
Publish == /\ route = "locked" /\ route' = "held"
           /\ UNCHANGED accept
Announce == /\ accept = "asleep" /\ accept' = "announced"
            /\ UNCHANGED route
Serve == /\ accept = "announced"
         /\ (route = "looking" \/ Mode = "omit"
             \/ (Mode = "atomic" /\ route = "locked"))
         /\ accept' = "allowed" /\ UNCHANGED route
Next == Check \/ Publish \/ Announce \/ Serve \/ UNCHANGED vars
Goal == ~(route = "held" /\ accept = "allowed")
=====================================================================
