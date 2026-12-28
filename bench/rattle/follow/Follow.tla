---------------------------- MODULE Follow ----------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES phase, home, left, helper, other, attempts, ignored
vars == <<phase, home, left, helper, other, attempts, ignored>>

(* One dual poll, two jobs initially at the neighbor. Either job can
   go to a competitor between observation and consumption. Home can
   become ready at any point, including after observing the neighbor.
   A terminal "home" state means control returns to home selection. *)
Init ==
  /\ phase = "poll" /\ home = FALSE /\ left = 2
  /\ helper = 0 /\ other = 0 /\ attempts = 0 /\ ignored = FALSE

Arrive ==
  /\ ~home /\ home' = TRUE
  /\ UNCHANGED <<phase, left, helper, other, attempts, ignored>>

Compete ==
  /\ left > 0 /\ left' = left - 1 /\ other' = other + 1
  /\ UNCHANGED <<phase, home, helper, attempts, ignored>>

Observe ==
  /\ phase = "poll" /\ (home \/ left > 0)
  /\ phase' = IF home /\ Mode # "ignore" THEN "home" ELSE "first"
  /\ ignored' = (home /\ phase' = "first")
  /\ UNCHANGED <<home, left, helper, other, attempts>>

Check ==
  /\ phase \in {"first", "extra"}
  /\ attempts' = attempts + 1
  /\ LET took == left > 0
         owes == (phase = "first" \/ Mode = "chain") /\ (took \/ Mode = "stale")
     IN /\ left' = IF took THEN left - 1 ELSE left
        /\ helper' = IF took THEN helper + 1 ELSE helper
        /\ phase' = IF owes THEN "extra" ELSE "home"
  /\ UNCHANGED <<home, other, ignored>>

Next == Arrive \/ Compete \/ Observe \/ Check \/ UNCHANGED vars
Goal ==
  /\ left + helper + other = 2
  /\ ~ignored
  /\ attempts <= 2
  /\ (phase = "extra" => attempts = 1 /\ helper = 1)
  /\ (phase = "home" /\ attempts = 1 => helper = 0)
=========================================================================
