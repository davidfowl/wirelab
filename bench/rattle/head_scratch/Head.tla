----------------------------- MODULE Head -----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES holder, step, saved, offset
vars == <<holder, step, saved, offset>>

(* Follow a single allocation through two possible workers. A worker
   can resume a parked reply, regardless of who first wrote it. *)
Workers == {1,2}
Init ==
  /\ holder \in Workers
  /\ step = "writing"
  /\ saved = {}
  /\ offset = 0

Park ==
  /\ step = "writing"
  /\ step' = "parked"
  /\ holder' = 0
  /\ offset' = 13
  /\ saved' = IF Mode = "early" THEN {holder} ELSE {}

Resume(w) ==
  /\ step = "parked"
  /\ step' = "resumed"
  /\ holder' = w
  /\ offset' = IF Mode = "reset" THEN 0 ELSE offset
  /\ UNCHANGED saved

Finish ==
  /\ step \in {"writing","resumed"}
  /\ step' = "done"
  /\ saved' = IF Mode = "copy" THEN Workers ELSE {holder}
  /\ holder' = 0
  /\ offset' = 0

Next == Park \/ (\E w \in Workers: Resume(w)) \/ Finish \/ UNCHANGED vars
Goal ==
  /\ IF step = "done" THEN saved \in {{1},{2}} ELSE saved = {}
  /\ step = "resumed" => offset = 13
  /\ (holder \in Workers) = (step \in {"writing","resumed"})
=======================================================================
