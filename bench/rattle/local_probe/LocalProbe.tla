------------------------- MODULE LocalProbe -------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES ready, earned, previous, path, checks, local, skipped
vars == <<ready, earned, previous, path, checks, local, skipped>>

(* One eligible helper starts with no credit, one event in each set.
   Competitors can win a token after the poll indicates readiness.
   Home and remote sets do not receive additional events. *)
Init == /\ ready = {"home", "neighbor"}
        /\ earned = FALSE /\ previous = "none" /\ path = "next"
        /\ checks = 0 /\ local = 0 /\ skipped = FALSE

Pick == /\ path = "next" /\ (earned \/ ready # {})
        /\ path' = IF earned THEN "probe"
                   ELSE IF "home" \in ready /\ Mode # "priority" THEN "home"
                   ELSE "neighbor"
        /\ checks' = IF path' = "probe" THEN checks + 1 ELSE checks
        /\ skipped' = (path' = "neighbor" /\ "home" \in ready)
        /\ earned' = FALSE
        /\ UNCHANGED <<ready, previous, local>>

Return ==
    /\ path # "next"
    /\ LET owner == IF path = "probe" THEN "home" ELSE path
           hit == owner \in ready
       IN /\ ready' = ready \ {owner}
          /\ previous' = IF hit THEN owner ELSE "miss"
          /\ local' = IF hit /\ owner = "home" THEN local + 1 ELSE local
          /\ earned' = (Mode # "skip" /\ (hit \/ Mode = "stale")
                         /\ (owner = "home" \/ Mode = "previous"))
    /\ path' = "next"
    /\ UNCHANGED <<checks, skipped>>

Compete == /\ \E r \in ready: ready' = ready \ {r}
           /\ UNCHANGED <<earned, previous, path, checks, local, skipped>>

Next == Pick \/ Return \/ Compete \/ UNCHANGED vars
Goal == /\ checks + (IF earned THEN 1 ELSE 0) = local
        /\ ~skipped
        /\ (path = "next" => earned = (previous = "home"))
=====================================================================
