----------------------------- MODULE Turn -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES checking, queued, drain, spare, skipped, signal, claim, closed
vars == <<checking, queued, drain, spare, skipped, signal, claim, closed>>

(* One room and one remaining queue place. Two workers can receive
   successive one-shot events. A prior drain can free a slot while
   accept is in flight. One separate waiter may be observed by both
   voluntary handover and the keeper. All counters are abstract. *)
Init == /\ checking = 0 /\ queued = 0
        /\ drain = TRUE /\ spare = FALSE /\ skipped = FALSE
        /\ signal = FALSE /\ claim = FALSE /\ closed = FALSE
Start == /\ checking < 2 /\ queued = 0 /\ ~spare
         /\ (checking = 0 \/ Mode = "overlap")
         /\ checking' = checking + 1
         /\ UNCHANGED <<queued, drain, spare, skipped, signal, claim, closed>>
Publish == /\ checking > 0 /\ checking' = checking - 1
           /\ skipped' = (skipped \/ (Mode = "jump" /\ spare /\ drain))
           /\ queued' = queued + 1
           /\ UNCHANGED <<drain, spare, signal, claim, closed>>
Vacate == /\ ~spare /\ spare' = TRUE
          /\ UNCHANGED <<checking, queued, drain, skipped, signal, claim, closed>>
Promote == /\ spare /\ drain /\ drain' = FALSE /\ spare' = FALSE
           /\ UNCHANGED <<checking, queued, skipped, signal, claim, closed>>
Observe == /\ ~closed /\ signal' = TRUE
           /\ UNCHANGED <<checking, queued, drain, spare, skipped, claim, closed>>
Volunteer == /\ signal /\ (~closed \/ Mode = "stale")
             /\ claim' = TRUE
             /\ UNCHANGED <<checking, queued, drain, spare, skipped, signal, closed>>
Keeper == /\ ~claim /\ closed' = TRUE
          /\ UNCHANGED <<checking, queued, drain, spare, skipped, signal, claim>>
Next == Start \/ Publish \/ Vacate \/ Promote \/ Observe \/ Volunteer \/ Keeper \/ UNCHANGED vars
Goal == queued <= 1 /\ ~skipped /\ ~(claim /\ closed)
=======================================================================
