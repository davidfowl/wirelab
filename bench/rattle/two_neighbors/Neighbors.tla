---------------------------- MODULE Neighbors ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Mode
VARIABLES waiting, seats, busy, done, claim, holder, lost
vars == <<waiting, seats, busy, done, claim, holder, lost>>

(* Project one owner with two local workers and two distinct helpers.
   All four may try the same two generation-validated guests. Successful
   takes remove a seat. A volunteer may announce a claim before leaving.
   Another worker may leave while that claim is pending. No next generation,
   keeper expiry, scheduling delays, new arrivals or fairness here. *)
Workers == {0, 1, 2, 3}
None == 4
Tag(w) == IF Mode = "alias" /\ w = 3 THEN 2 ELSE w

Init ==
  /\ waiting = Workers /\ seats = {0, 1}
  /\ busy = {} /\ done = {} /\ claim = None /\ holder = None /\ lost = FALSE

Take(w, s) ==
  /\ w \in waiting /\ s \in seats
  /\ waiting' = waiting \ {w}
  /\ seats' = IF Mode = "copy" /\ w = 3 THEN seats ELSE seats \ {s}
  /\ busy' = busy \cup {w}
  /\ UNCHANGED <<done, claim, holder, lost>>

Offer(w) ==
  /\ w \in busy /\ claim = None
  /\ claim' = Tag(w) /\ holder' = w
  /\ UNCHANGED <<waiting, seats, busy, done, lost>>

Leave(w) ==
  /\ w \in busy
  /\ busy' = busy \ {w} /\ done' = done \cup {w}
  /\ LET clear == (claim = Tag(w)) \/ (Mode = "any" /\ claim # None)
     IN /\ claim' = IF clear THEN None ELSE claim
        /\ lost' = (clear /\ holder # w)
  /\ holder' = IF holder = w THEN None ELSE holder
  /\ UNCHANGED <<waiting, seats>>

Next == (\E w \in Workers:
           (\E s \in {0, 1}: Take(w, s)) \/ Offer(w) \/ Leave(w))
        \/ UNCHANGED vars

Goal == /\ Cardinality(seats) + Cardinality(busy) + Cardinality(done) = 2
        /\ ~lost
        /\ (holder # None => holder \in busy /\ claim = Tag(holder))
        /\ (holder = None => claim = None)
=============================================================================
