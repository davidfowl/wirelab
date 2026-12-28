--------------------------- MODULE Probe ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES ready, earned, path, probes, visits, spare, skipped
vars == <<ready, earned, path, probes, visits, spare, skipped>>

(* One eligible helper, one event per set, no fresh arrivals. The
   initial credit represents a previous guest. Other workers may
   remove either token at any time, even after a ready indication.
   A successful take abstracts a visit, including owner-side work. *)
Init == /\ ready = {"home", "neighbor"}
        /\ earned = TRUE /\ path = "next"
        /\ probes = 0 /\ visits = 0 /\ spare = FALSE /\ skipped = FALSE

Pick ==
    /\ path = "next" /\ (earned \/ ready # {})
    /\ path' = IF earned /\ Mode # "bypass" THEN "probe"
               ELSE IF "home" \in ready THEN "home" ELSE "neighbor"
    /\ probes' = IF path' = "probe" THEN probes + 1 ELSE probes
    /\ earned' = FALSE
    /\ spare' = (Mode = "spare" /\ earned)
    /\ skipped' = (earned /\ path' # "probe")
    /\ UNCHANGED <<ready, visits>>

Complete ==
    /\ path # "next"
    /\ LET destination == IF path = "probe" THEN "home" ELSE path
           hit == destination \in ready
       IN /\ ready' = ready \ {destination}
          /\ visits' = IF hit THEN visits + 1 ELSE visits
          /\ earned' = (hit \/ (Mode = "retry" /\ path = "probe"))
    /\ path' = "next"
    /\ UNCHANGED <<probes, spare, skipped>>

Compete ==
    /\ \E r \in ready: ready' = ready \ {r}
    /\ UNCHANGED <<earned, path, probes, visits, spare, skipped>>

Next == Pick \/ Complete \/ Compete \/ UNCHANGED vars
Goal == /\ probes + (IF earned THEN 1 ELSE 0) <= visits + 1
        /\ ~spare /\ ~skipped
====================================================================
