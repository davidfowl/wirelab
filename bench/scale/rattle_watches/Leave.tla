--------------------------- MODULE Leave ---------------------------
CONSTANT Mode
VARIABLES claim, waiter, leaving, extra
vars == <<claim, waiter, leaving, extra>>

(* One worker has volunteered to depart for an outstanding waiter.
   The oldest peer is eligible even under the longer quiet interval.
   A keeper acting before promotion makes one unnecessary retirement.
   The shared case assumes the claim remains live until promotion. *)
Init == /\ claim = TRUE /\ waiter = TRUE
        /\ leaving = FALSE /\ extra = FALSE
Begin == /\ ~leaving /\ leaving' = TRUE
         /\ claim' = IF Mode = "split" THEN FALSE ELSE claim
         /\ UNCHANGED <<waiter, extra>>
Promote == /\ leaving /\ waiter /\ waiter' = FALSE /\ claim' = FALSE
           /\ UNCHANGED <<leaving, extra>>
Expire == /\ Mode = "expiry" /\ claim /\ claim' = FALSE
          /\ UNCHANGED <<waiter, leaving, extra>>
Keeper == /\ waiter /\ ~claim /\ extra' = TRUE
          /\ UNCHANGED <<claim, waiter, leaving>>
Next == Begin \/ Promote \/ Expire \/ Keeper \/ UNCHANGED vars
Goal == ~extra
====================================================================
