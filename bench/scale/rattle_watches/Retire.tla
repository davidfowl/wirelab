---------------------------- MODULE Retire ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES waiter, closes, finishing, sample, choice
vars == <<waiter, closes, finishing, sample, choice>>

(* A waiting socket in room 2. Local A is oldest on the first check,
   remote B is next, local C last. A worker can take A to finish output
   before it frees a place. During grace, a sibling place may free up. *)
Init == /\ waiter = TRUE /\ closes = 0 /\ finishing = FALSE
        /\ sample = "idle" /\ choice = "none"
Change == /\ waiter /\ closes = 0 /\ sample = "idle"
          /\ sample' \in {"vacant", "readable"}
          /\ UNCHANGED <<waiter, closes, finishing, choice>>
UseSpare == /\ waiter /\ sample = "vacant" /\ Mode # "stale"
            /\ waiter' = FALSE
            /\ UNCHANGED <<closes, finishing, sample, choice>>
Close == /\ waiter /\ (sample # "vacant" \/ Mode = "stale")
         /\ (closes = 0 \/ (Mode = "forget" /\ finishing /\ closes = 1))
         /\ choice' = IF sample = "readable"
                      THEN IF Mode = "skip" THEN "C" ELSE "B"
                      ELSE IF closes = 0 THEN "A" ELSE "B"
         /\ closes' = closes + 1
         /\ UNCHANGED <<waiter, finishing, sample>>
Take == /\ closes = 1 /\ ~finishing /\ finishing' = TRUE
        /\ UNCHANGED <<waiter, closes, sample, choice>>
Leave == /\ waiter /\ finishing /\ waiter' = FALSE
         /\ UNCHANGED <<closes, finishing, sample, choice>>
Next == Change \/ UseSpare \/ Close \/ Take \/ Leave \/ UNCHANGED vars
Goal == /\ closes <= 1 /\ choice # "C"
        /\ (sample = "vacant" => closes = 0)
=======================================================================
