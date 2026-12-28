--------------------------- MODULE Notice ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES moved, left, owner, phase, seenMove, seenLeft, committed
vars == <<moved, left, owner, phase, seenMove, seenLeft, committed>>

(* An initial notice at movement and departure counters zero. The next
   scan is eligible. Model one change to each fact either side of the
   scan. The lock spans the final comparison and commitment. *)
Init == /\ moved = 0 /\ left = 0 /\ owner = 0
        /\ phase = 0 /\ seenMove = 0 /\ seenLeft = 0 /\ committed = FALSE
Change == /\ phase < 3
          /\ \/ /\ moved = 0 /\ moved' = 1 /\ UNCHANGED <<left, owner>>
             \/ /\ left = 0 /\ left' = 1 /\ UNCHANGED <<moved, owner>>
             \/ /\ owner = 0 /\ owner' = 1 /\ UNCHANGED <<moved, left>>
          /\ UNCHANGED <<phase, seenMove, seenLeft, committed>>
ReadMove == /\ phase = 0 /\ seenMove' = moved /\ phase' = 1
            /\ UNCHANGED <<moved, left, owner, seenLeft, committed>>
CheckOwner == Mode \in {"identity", "scanOnly"}
Scan == /\ phase = 1 /\ seenLeft' = left
        /\ phase' = IF (Mode = "ignoreMove" \/ seenMove = 0) /\
                       (Mode = "ignoreLeft" \/ left = 0) /\
                       (~CheckOwner \/ owner = 0) THEN 2 ELSE 4
        /\ UNCHANGED <<moved, left, owner, seenMove, committed>>
Commit == /\ phase = 2 /\ phase' = 3
          /\ committed' = ((Mode # "identity" \/ owner = 0) /\
                          (Mode = "noFinal" \/ (seenMove = moved /\ seenLeft = left)))
          /\ UNCHANGED <<moved, left, owner, seenMove, seenLeft>>
Next == Change \/ ReadMove \/ Scan \/ Commit \/ (phase >= 3 /\ UNCHANGED vars)
Goal == committed => (moved = 0 /\ left = 0 /\ ((Mode # "sameOwner" /\ ~CheckOwner) \/ owner = 0))
=====================================================================
