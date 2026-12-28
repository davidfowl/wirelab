------------------------- MODULE Date -------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES local, index, errors
vars == <<local, index, errors>>

(* Distinct workers can run in any order. Keys are the integer
   seconds. The cached rendering is represented by the same integer.
   A sample of 3 stands in for an invalid clock or calendar result. *)
Workers == {1,2}
Input == << <<0, 1, 0, 3, 0>>, <<2, 2, 0, 1, 2>> >>
Invalid == 3
Empty == 4

Init ==
  /\ local = [w \in Workers |-> Empty]
  /\ index = [w \in Workers |-> 1]
  /\ errors = {}

Step(w) ==
  /\ index[w] <= 5
  /\ LET sample == Input[w][index[w]]
         old == local[w]
         hit == old = sample \/ (Mode = "rollback" /\ old # Empty /\ old > sample)
         output == IF hit \/ (Mode = "invalid" /\ sample = Invalid) THEN old ELSE sample
         target == IF Mode = "share" THEN 3 - w ELSE w
     IN /\ local' = IF sample = Invalid THEN local ELSE [local EXCEPT ![target] = output]
        /\ errors' = IF output # sample THEN {"wrong second"}
                     ELSE IF local'[3 - w] # local[3 - w] THEN {"other worker"} ELSE errors
  /\ index' = [index EXCEPT ![w] = @ + 1]

Next == (\E w \in Workers: Step(w)) \/ UNCHANGED vars
Goal == errors = {}
============================================================================
