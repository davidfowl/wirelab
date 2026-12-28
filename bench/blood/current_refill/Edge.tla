----------------------------- MODULE Edge -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES scan, noticed, due, ready, done, lost
vars == <<scan, noticed, due, ready, done, lost>>

(* One sustained waiter. The incumbent either stays quiet, or its
   first byte is ready at 950 ms. Idle and waiter origins coincide.
   Zero scheduler lag except for the explicit inherited-notice case. *)
Init == /\ scan = (IF Mode = "inherited" THEN 925 ELSE 800)
        /\ noticed = (Mode = "inherited")
        /\ due \in {0, 950}
        /\ ready = FALSE /\ done = FALSE /\ lost = FALSE
Return == /\ ~done /\ due # 0 /\ ~ready /\ due <= scan
          /\ ready' = TRUE
          /\ UNCHANGED <<scan, noticed, due, done, lost>>
Poll == /\ ~done /\ (due = 0 \/ ready \/ scan < due)
        /\ IF scan < 925 THEN
              /\ scan' = (IF Mode = "coarse" \/ scan + 100 < 925 THEN scan + 100 ELSE 925)
              /\ noticed' = FALSE
              /\ UNCHANGED <<done, lost>>
           ELSE IF ~noticed THEN
              /\ scan' = scan + 50 /\ noticed' = TRUE
              /\ UNCHANGED <<done, lost>>
           ELSE
              /\ done' = TRUE
              /\ lost' = (due # 0 /\ (~ready \/ Mode = "blind"))
              /\ UNCHANGED <<scan, noticed>>
        /\ UNCHANGED <<due, ready>>
Next == Return \/ Poll \/ (done /\ UNCHANGED vars)
(* Model the final read as preserving a ready owner. Only a quiet
   owner's retirement supplies a reply time in this abstraction. *)
Goal == ~lost /\ (done /\ due = 0 => scan < 1000)
=======================================================================
